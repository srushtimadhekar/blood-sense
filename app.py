from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_mysqldb import MySQL
import re
from werkzeug.security import check_password_hash, generate_password_hash
import MySQLdb
from datetime import date, datetime, timedelta
from uuid import uuid4

app = Flask(__name__)
app.secret_key = 'your_secret_key'

app.config['MYSQL_HOST']     = 'localhost'
app.config['MYSQL_USER']     = 'root'
app.config['MYSQL_PASSWORD'] = 'c@lient098'
app.config['MYSQL_DB']       = 'blood_bank_db'

mysql = MySQL(app)

# ---------- URGENCY SCORING ----------

def get_urgency(item):
    """
    Computes an urgency score (0-100) for a blood_inventory row.
    Works with both DictCursor rows and plain tuple rows.

    Score >= 70  -> 'critical'
    Score >= 40  -> 'warning'
    Otherwise    -> 'ok'
    """
    today = date.today()

    if isinstance(item, dict):
        expiry  = item.get('expiry_date')
        units   = item.get('available_units', 0)
        product = item.get('product_type') or ''
    else:
        # tuple order: id(0), blood_group(1), available_units(2), last_updated(3),
        #              expiry_date(4), product_type(5), storage_conditions(6),
        #              shelf_life(7), blood_type(8)
        expiry  = item[4]
        units   = item[2]
        product = item[5] or ''

    score  = 0
    reason = []

    # --- Expiry scoring ---
    if expiry:
        days_left = (expiry - today).days
        if days_left <= 0:
            score += 60
            reason.append("Expired")
        elif days_left <= 3:
            score += 50
            reason.append(f"Expires in {days_left}d")
        elif days_left <= 7:
            score += 35
            reason.append(f"Expires in {days_left}d")
        elif days_left <= 14:
            score += 20
            reason.append(f"Expires in {days_left}d")
    else:
        reason.append("No expiry set")

    # --- Stock scoring (thresholds differ by product type) ---
    low_threshold = {'Platelets': 5, 'PRBC': 10, 'FFP': 8}.get(product, 10)

    if units == 0:
        score += 40
        reason.append("Out of stock")
    elif units <= low_threshold:
        score += 25
        reason.append(f"Low stock ({units} units)")
    elif units <= low_threshold * 2:
        score += 10
        reason.append(f"Moderate stock ({units} units)")

    score = min(score, 100)

    if score >= 70:
        level = 'critical'
    elif score >= 40:
        level = 'warning'
    else:
        level = 'ok'

    return {
        'score':  score,
        'level':  level,
        'reason': ', '.join(reason) if reason else 'Good'
    }


# ---------- ROUTES ----------

@app.route('/')
def home():
    return render_template('home.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/contact')
def contact():
    return render_template('contact.html')

@app.route('/why-donate')
def why_donate():
    return render_template('why_donate.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    msg = ''
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        cursor = mysql.connection.cursor()
        cursor.execute('SELECT * FROM users WHERE username = %s', (username,))
        user = cursor.fetchone()

        if user:
            if check_password_hash(user[2], password):
                session['loggedin']  = True
                session['user_id']   = user[0]
                session['username']  = user[1]
                session['role']      = user[6]

                if session['role'] == 'Donor':
                    return redirect(url_for('donor_dashboard'))
                elif session['role'] == 'Receiver':
                    return redirect(url_for('receiver_dashboard'))
                elif session['role'] == 'Staff':
                    return redirect(url_for('staff_dashboard'))
                else:
                    flash('Invalid user role.', 'danger')
                    return redirect(url_for('login'))
            else:
                msg = 'Incorrect username/password!'
        else:
            msg = 'No user found!'

    return render_template('login.html', msg=msg)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        role = request.form.get('role')
        if role == 'Donor':
            return redirect(url_for('donor_register'))
        elif role == 'Receiver':
            return redirect(url_for('receiver_register'))
        elif role == 'Staff':
            return redirect(url_for('staff_register'))
        else:
            flash('Please select a valid role', 'danger')
    return render_template('register.html')


@app.route('/donor_register', methods=['GET', 'POST'])
def donor_register():
    msg = ""
    if request.method == 'POST':
        username         = request.form['username']
        password         = request.form['password']
        confirm_password = request.form['confirm_password']
        email            = request.form['email']
        address          = request.form['address']
        name             = request.form['name']
        dob              = request.form['dob']
        gender           = request.form['gender']

        cursor = mysql.connection.cursor()
        try:
            cursor.execute('SELECT * FROM users WHERE username = %s OR email = %s', (username, email))
            account = cursor.fetchone()

            if account:
                msg = 'Account already exists with this username or email!'
                flash(msg, 'danger')
            elif password != confirm_password:
                msg = 'Passwords do not match!'
                flash(msg, 'danger')
            elif not re.match(r'[^@]+@[^@]+\.[^@]+', email):
                msg = 'Invalid email address!'
                flash(msg, 'danger')
            elif not all([username, password, email, address, name, dob, gender]):
                msg = 'Please fill out all required fields!'
                flash(msg, 'warning')
            else:
                hashed_password = generate_password_hash(password)
                cursor.execute('''INSERT INTO users (username, password, email, address, role)
                                  VALUES (%s, %s, %s, %s, %s)''',
                               (username, hashed_password, email, address, 'Donor'))
                mysql.connection.commit()
                user_id = cursor.lastrowid

                cursor.execute('''INSERT INTO donors (user_id, name, dob, gender)
                                  VALUES (%s, %s, %s, %s)''',
                               (user_id, name, dob, gender))
                mysql.connection.commit()

                flash('You have successfully registered as a donor!', 'success')
                return redirect(url_for('login'))

        except Exception as e:
            flash(f"An error occurred: {e}", 'danger')
            app.logger.error(f"Error occurred: {e}")
        finally:
            cursor.close()

    return render_template('donor_register.html', msg=msg)


@app.route('/receiver-register', methods=['GET', 'POST'])
def receiver_register():
    if request.method == 'POST':
        username         = request.form['username']
        password         = request.form['password']
        confirm_password = request.form['confirm_password']
        email            = request.form.get('email')
        address          = request.form.get('address')
        organization_name = request.form.get('organization_name')
        type_of_receiver  = request.form.get('type_of_receiver')
        contact_number    = request.form.get('contact_number')
        license_number    = request.form.get('license_number')

        cursor = mysql.connection.cursor()
        cursor.execute('SELECT * FROM users WHERE username = %s OR email = %s', (username, email))
        account = cursor.fetchone()

        if account:
            flash('Account already exists!', 'danger')
        elif password != confirm_password:
            flash('Passwords do not match!', 'danger')
        elif not re.match(r'[^@]+@[^@]+\.[^@]+', email):
            flash('Invalid email address!', 'danger')
        elif not all([username, password, email, address, organization_name,
                      type_of_receiver, contact_number, license_number]):
            flash('Please fill out all required fields!', 'warning')
        else:
            cursor.execute('''INSERT INTO users (username, password, email, address, role)
                              VALUES (%s, %s, %s, %s, %s)''',
                           (username, generate_password_hash(password), email, address, 'Receiver'))
            user_id = cursor.lastrowid
            cursor.execute('''INSERT INTO receiver (user_id, organization_name, type_of_receiver,
                              contact_number, license_number) VALUES (%s, %s, %s, %s, %s)''',
                           (user_id, organization_name, type_of_receiver, contact_number, license_number))
            mysql.connection.commit()
            flash('You have successfully registered as a receiver!', 'success')
            return redirect(url_for('login'))

    return render_template('receiver_register.html')


@app.route('/staff-register', methods=['GET', 'POST'])
def staff_register():
    if request.method == 'POST':
        username         = request.form['username']
        password         = request.form['password']
        confirm_password = request.form['confirm_password']
        email            = request.form.get('email')
        full_name        = request.form.get('full_name')
        contact_number   = request.form.get('contact_number')
        shift            = request.form.get('shift')
        staff_id         = "STF" + uuid4().hex[:6].upper()

        cursor = mysql.connection.cursor()
        cursor.execute('SELECT * FROM users WHERE username = %s OR email = %s', (username, email))
        account = cursor.fetchone()

        if account:
            flash('Account already exists!', 'danger')
        elif password != confirm_password:
            flash('Passwords do not match!', 'danger')
        elif not re.match(r'[^@]+@[^@]+\.[^@]+', email):
            flash('Invalid email address!', 'danger')
        elif not all([username, password, email, full_name, contact_number, shift]):
            flash('Please fill out all required fields!', 'warning')
        else:
            cursor.execute('''INSERT INTO users (username, password, email, address, role)
                              VALUES (%s, %s, %s, %s, %s)''',
                           (username, generate_password_hash(password), email, "", 'Staff'))
            user_id = cursor.lastrowid
            cursor.execute('''INSERT INTO staff (user_id, full_name, staff_id, contact_number, shift)
                              VALUES (%s, %s, %s, %s, %s)''',
                           (user_id, full_name, staff_id, contact_number, shift))
            mysql.connection.commit()
            flash('You have successfully registered as a staff member!', 'success')
            return redirect(url_for('login'))

    return render_template('staff_register.html')


@app.route('/dashboard', methods=['GET', 'POST'])
def dashboard():
    if 'loggedin' not in session:
        return redirect(url_for('login'))

    user    = get_user_by_username(session['username'])
    role    = user['role']
    user_id = user['id']

    if role == 'Receiver':
        flash(f'Welcome to LifeLine Blood Bank, {user["name"]}!', 'success')
        if request.method == 'POST':
            form   = request.form
            cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
            cursor.execute('''INSERT INTO blood_requests (user_id, blood_group, quantity, priority,
                              required_by, address) VALUES (%s, %s, %s, %s, %s, %s)''',
                           (user_id, form['blood_group'], form['quantity'],
                            form['priority'], form['required_by'], form['address']))
            mysql.connection.commit()
            flash('Your blood request has been successfully submitted!', 'success')
        pending_requests = get_user_blood_requests(user_id)
        return render_template('receiver_dashboard.html', role=role, pending_requests=pending_requests)

    elif role == 'Staff':
        return redirect(url_for('staff_dashboard'))

    return render_template('dashboard.html', role=role)


@app.route('/donor_dashboard', methods=['GET', 'POST'])
def donor_dashboard():
    if 'loggedin' not in session:
        return redirect(url_for('login'))

    username = session['username']
    cursor   = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM users WHERE username = %s', (username,))
    user = cursor.fetchone()

    if user:
        role    = user['role']
        user_id = user['id']

        if role == 'Donor':
            cursor.execute('SELECT * FROM donor_details WHERE user_id = %s', [user_id])
            donor_info = cursor.fetchone()
            cursor.execute('SELECT * FROM campaigns ORDER BY date ASC LIMIT 1')
            campaign = cursor.fetchone()

            if request.method == 'POST':
                form = request.form
                if donor_info:
                    cursor.execute('''UPDATE donor_details SET weight=%s, blood_group=%s,
                                      diseases=%s WHERE user_id=%s''',
                                   (form['weight'], form['blood_group'], form['diseases'], user_id))
                    flash('Your donor details have been updated successfully!')
                else:
                    cursor.execute('''INSERT INTO donor_details (user_id, weight, blood_group, diseases)
                                      VALUES (%s, %s, %s, %s)''',
                                   (user_id, form['weight'], form['blood_group'], form['diseases']))
                    flash('Thank you for your contribution! You are awesome.')
                mysql.connection.commit()

            return render_template('donor_dashboard.html', role=role,
                                   donor_info=donor_info, campaign=campaign)
        else:
            flash('You are not a donor.')
            return redirect(url_for('dashboard'))
    else:
        flash('User not found. Please log in again.')
        return redirect(url_for('login'))


@app.route('/receiver_dashboard', methods=['GET', 'POST'])
def receiver_dashboard():
    if 'user_id' not in session or session.get('role', '').lower() != 'receiver':
        flash('You must be logged in as a Receiver to view this page.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']

    if request.method == 'POST':
        blood_group = request.form.get('blood_group')
        priority    = request.form.get('priority')
        required_by = request.form.get('required_by')
        address     = request.form.get('address')

        try:
            quantity = int(request.form.get('quantity'))
        except (ValueError, TypeError):
            flash("Invalid quantity value.", "danger")
            return redirect(url_for('receiver_dashboard'))

        cursor = mysql.connection.cursor()
        cursor.execute("""INSERT INTO blood_requests
                          (user_id, blood_group, quantity, priority, required_by, address,
                           status, staff_approval)
                          VALUES (%s, %s, %s, %s, %s, %s, 'Pending', 'Pending')""",
                       (user_id, blood_group, quantity, priority, required_by, address))
        mysql.connection.commit()
        cursor.close()
        flash("Blood request submitted successfully.", "success")
        return redirect(url_for('receiver_dashboard'))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("SELECT * FROM blood_requests WHERE user_id = %s AND status = 'Pending'", (user_id,))
    pending_requests = cursor.fetchall()
    cursor.close()

    return render_template('receiver_dashboard.html', pending_requests=pending_requests)


@app.route('/cancel_request/<int:request_id>', methods=['GET', 'POST'])
def cancel_request(request_id):
    if 'user_id' not in session or session.get('role', '').lower() != 'receiver':
        flash('Unauthorized access.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    cursor  = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM blood_requests WHERE id = %s AND user_id = %s', (request_id, user_id))
    request_data = cursor.fetchone()

    if request_data:
        if request_data['status'] == 'Pending':
            if request.method == 'POST':
                cursor.execute('DELETE FROM blood_requests WHERE id = %s', (request_id,))
                mysql.connection.commit()
                flash('Your blood request has been canceled successfully!', 'success')
                cursor.close()
                return redirect(url_for('receiver_dashboard'))
            cursor.close()
            return render_template('cancel_request.html', request=request_data)
        else:
            flash('Cannot cancel a completed or fulfilled request!', 'warning')
    else:
        flash('Blood request not found or unauthorized access!', 'danger')

    cursor.close()
    return redirect(url_for('receiver_dashboard'))


@app.route('/update_request/<int:request_id>', methods=['GET', 'POST'])
def update_request(request_id):
    if 'user_id' not in session or session.get('role', '').lower() != 'receiver':
        flash('Unauthorized access.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    cursor  = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM blood_requests WHERE id = %s AND user_id = %s', (request_id, user_id))
    db_request = cursor.fetchone()

    if db_request:
        if request.method == 'POST':
            form        = request.form
            blood_group = form.get('blood_group')
            priority    = form.get('priority')
            required_by = form.get('required_by')
            address     = form.get('address')

            try:
                quantity = int(form.get('quantity'))
            except (ValueError, TypeError):
                flash("Invalid quantity value.", "danger")
                cursor.close()
                return render_template('update_request.html', request=db_request)

            cursor.execute('''UPDATE blood_requests
                              SET blood_group=%s, quantity=%s, priority=%s,
                                  required_by=%s, address=%s
                              WHERE id=%s''',
                           (blood_group, quantity, priority, required_by, address, request_id))
            mysql.connection.commit()
            cursor.close()
            flash('Your blood request has been updated successfully!', 'success')
            return redirect(url_for('receiver_dashboard'))

        cursor.close()
        return render_template('update_request.html', request=db_request)

    flash('Blood request not found or unauthorized access!', 'danger')
    cursor.close()
    return redirect(url_for('receiver_dashboard'))


@app.route('/staff_dashboard')
def staff_dashboard():
    if not session.get('loggedin') or session['role'] != 'Staff':
        return redirect(url_for('login'))

    inventory        = fetch_blood_inventory()
    pending_requests = fetch_pending_blood_requests()
    campaigns        = fetch_campaigns()

    return render_template('staff_dashboard.html',
                           blood_inventory=inventory,
                           pending_requests=pending_requests,
                           campaigns=campaigns)


@app.route('/view_requests')
def view_requests():
    if 'loggedin' not in session:
        return redirect(url_for('login'))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM blood_requests ORDER BY required_by ASC')
    requests = cursor.fetchall()

    return render_template('view_requests.html', requests=requests)


@app.route('/approve_request/<int:request_id>')
def approve_request(request_id):
    if session.get('role') != 'Staff':
        return redirect(url_for('login'))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('UPDATE blood_requests SET staff_approval = "Approved" WHERE id = %s', (request_id,))
    mysql.connection.commit()
    flash("Request Approved Successfully!", "success")
    return redirect(url_for('view_requests'))


@app.route('/reject_request/<int:request_id>')
def reject_request(request_id):
    if session.get('role') != 'Staff':
        return redirect(url_for('login'))

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('UPDATE blood_requests SET staff_approval = "Rejected" WHERE id = %s', (request_id,))
    mysql.connection.commit()
    flash("Request Rejected Successfully!", "danger")
    return redirect(url_for('view_requests'))


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ---------- BLOOD INVENTORY ROUTES ----------

@app.route('/blood_inventory', methods=['GET', 'POST'])
def blood_inventory():
    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)

    blood_group = request.form.get('blood_group', '')
    amount      = request.form.get('amount', '')

    query  = 'SELECT * FROM blood_inventory WHERE 1=1'
    params = []

    if blood_group:
        query += ' AND blood_group = %s'
        params.append(blood_group)
    if amount:
        query += ' AND available_units >= %s'
        params.append(amount)

    cursor.execute(query, params)
    raw_inventory = cursor.fetchall()

    # Attach urgency score to every row and sort: critical first
    inventory = []
    for item in raw_inventory:
        row = dict(item)
        row['urgency'] = get_urgency(item)
        inventory.append(row)

    sort_order = {'critical': 0, 'warning': 1, 'ok': 2}
    inventory.sort(key=lambda r: sort_order[r['urgency']['level']])

    # Summary counts for the alert banner
    counts = {'critical': 0, 'warning': 0, 'ok': 0}
    for row in inventory:
        counts[row['urgency']['level']] += 1

    current_date = date.today()
    cursor.execute('SELECT DISTINCT blood_group FROM blood_inventory')
    blood_groups = cursor.fetchall()

    return render_template('blood_inventory.html',
                           inventory=inventory,
                           blood_groups=blood_groups,
                           current_date=current_date,
                           counts=counts)


@app.route('/add_inventory', methods=['POST'])
def add_inventory():
    cursor = mysql.connection.cursor()

    blood_group     = request.form['blood_group']
    available_units = int(request.form['amount'])
    collection_date = request.form['collection_date']
    product_type    = request.form['product_type']

    product_info = {
        'PRBC':      {'shelf_life': 42,  'storage': 'Store at 2-6°C'},
        'Platelets': {'shelf_life': 5,   'storage': 'Store at room temperature'},
        'FFP':       {'shelf_life': 365, 'storage': 'Store at -18°C or colder'},
    }

    if product_type not in product_info:
        flash('Invalid product type selected.', 'danger')
        return redirect(url_for('blood_inventory'))

    shelf_life        = product_info[product_type]['shelf_life']
    storage_condition = product_info[product_type]['storage']

    collection_date_obj = datetime.strptime(collection_date, "%Y-%m-%d")
    expiry_date         = collection_date_obj + timedelta(days=shelf_life)

    cursor.execute("""INSERT INTO blood_inventory
                      (blood_group, available_units, last_updated, expiry_date,
                       product_type, storage_conditions, shelf_life)
                      VALUES (%s, %s, NOW(), %s, %s, %s, %s)""",
                   (blood_group, available_units, expiry_date.strftime("%Y-%m-%d"),
                    product_type, storage_condition, shelf_life))
    mysql.connection.commit()

    flash('Blood inventory added successfully!', 'success')
    return redirect(url_for('blood_inventory'))


@app.route('/edit_inventory/<int:id>', methods=['GET', 'POST'])
def edit_inventory(id):
    cur = mysql.connection.cursor()

    if request.method == 'GET':
        cur.execute("SELECT * FROM blood_inventory WHERE id = %s", [id])
        item = cur.fetchone()
        if not item:
            flash("Inventory item not found!", "danger")
            return redirect(url_for('blood_inventory'))
        return render_template('edit_inventory.html', item=item)

    if request.method == 'POST':
        available_units = request.form['amount']
        try:
            cur.execute("""UPDATE blood_inventory
                           SET available_units = %s, last_updated = NOW()
                           WHERE id = %s""", [available_units, id])
            mysql.connection.commit()
            flash("Inventory updated successfully!", "success")
        except Exception as e:
            flash(f"An error occurred while updating the inventory: {e}", "danger")
        finally:
            cur.close()
        return redirect(url_for('blood_inventory'))


@app.route('/delete_inventory/<int:id>', methods=['POST'])
def delete_inventory(id):
    if session.get('role') != 'Staff':
        flash("Unauthorized access!", "danger")
        return redirect(url_for('login'))

    cursor = mysql.connection.cursor()
    try:
        cursor.execute("DELETE FROM blood_inventory WHERE id = %s", (id,))
        mysql.connection.commit()
        flash("Inventory item deleted successfully!", "success")
    except Exception as e:
        flash(f"Error deleting inventory item: {str(e)}", "danger")
    finally:
        cursor.close()

    return redirect(url_for('blood_inventory'))


@app.route('/view_campaigns')
def view_campaigns():
    cursor = mysql.connection.cursor()
    cursor.execute("SELECT * FROM campaigns ORDER BY date ASC")
    campaigns = cursor.fetchall()
    cursor.close()
    return render_template('view_campaigns.html', campaigns=campaigns)


# ---------- HELPERS ----------

def fetch_blood_inventory():
    cursor    = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM blood_inventory')
    return cursor.fetchall()

def fetch_pending_blood_requests():
    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM blood_requests WHERE status = "Pending"')
    return cursor.fetchall()

def fetch_campaigns():
    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('SELECT * FROM campaigns')
    return cursor.fetchall()

def update_request_status(request_id, status):
    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute('UPDATE blood_requests SET status = %s WHERE id = %s', (status, request_id))
    mysql.connection.commit()


# ---------- ENTRY POINT ----------

if __name__ == '__main__':
    app.run(debug=True)