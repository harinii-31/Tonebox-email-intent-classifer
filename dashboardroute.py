@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    if request.method == 'POST':
        current_user.imap_email = request.form['imap_email']
        current_user.imap_password = request.form['imap_password']
        db.session.commit()
        return redirect(url_for('analyze'))
    return render_template('dashboard.html')
