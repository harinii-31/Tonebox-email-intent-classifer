from flask import Flask, render_template, redirect, url_for, request, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, login_required, logout_user, UserMixin, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import imaplib
import email
from email.header import decode_header

import re
import string
import nltk
from nltk.corpus import stopwords
from nltk.stem import WordNetLemmatizer

# NLTK setup
nltk.download('punkt')
nltk.download('stopwords')
nltk.download('wordnet')
stop_words = set(stopwords.words('english'))
lemmatizer = WordNetLemmatizer()

# Flask setup
app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key'  # Replace with your own secret
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
db = SQLAlchemy(app)

# Login setup
login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

# User model
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(200))
    imap_email = db.Column(db.String(100))
    imap_password = db.Column(db.String(200))  # In production, store encrypted

# Load user callback
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Preprocessing function
def preprocess_text(text):
    text = text.lower()
    text = re.sub(r'<.*?>', '', text)
    text = re.sub(r'http\S+|www\S+', '', text)
    text = re.sub(r'\S+@\S+', '', text)
    text = re.sub(r'\d+', '', text)
    text = text.translate(str.maketrans('', '', string.punctuation))
    tokens = nltk.word_tokenize(text)
    cleaned = [lemmatizer.lemmatize(word) for word in tokens if word not in stop_words]
    return ' '.join(cleaned)

# Email classifier
def classify_email(text):
    text = preprocess_text(text)
    if any(word in text for word in ["idiot", "shut up", "hate", "nonsense", "stupid"]):
        return "Toxic"
    elif any(word in text for word in ["not happy", "unacceptable", "poor", "rude", "disrespect"]):
        return "Rude"
    else:
        return "Safe"

@app.route('/')
def home():
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        hashed_pw = generate_password_hash(password)
        user = User(email=email, password=hashed_pw)
        db.session.add(user)
        db.session.commit()
        flash('Registered successfully. Please log in.')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password.')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    if request.method == 'POST':
        imap_email = request.form.get('imap_email')
        imap_password = request.form.get('imap_password')
        date_str = request.form.get('date')

        if not all([imap_email, imap_password, date_str]):
            flash('Please fill in all fields.', 'danger')
            return redirect(url_for('dashboard'))

        try:
            date_obj = datetime.strptime(date_str, '%Y-%m-%d')
            search_date = date_obj.strftime('%d-%b-%Y')
        except ValueError:
            flash('Invalid date format. Please use the date picker.', 'danger')
            return redirect(url_for('dashboard'))

        try:
            mail = imaplib.IMAP4_SSL('imap.gmail.com')
            mail.login(imap_email, imap_password)
            mail.select('inbox')

            status, email_ids = mail.search(None, f'SINCE {search_date}')
            if status != 'OK':
                flash('No emails found.', 'info')
                return redirect(url_for('dashboard'))

            email_ids = email_ids[0].split()
            emails = []

            for e_id in email_ids[:20]:
                status, data = mail.fetch(e_id, '(RFC822)')
                if status != 'OK':
                    continue

                raw = email.message_from_bytes(data[0][1])
                subject = raw.get('Subject', '(No Subject)')
                sender = raw.get('From', '(Unknown Sender)')
                body = ''

                if raw.is_multipart():
                    for part in raw.walk():
                        content_type = part.get_content_type()
                        content_disposition = str(part.get("Content-Disposition"))
                        if content_type == 'text/plain' and 'attachment' not in content_disposition:
                            body = part.get_payload(decode=True).decode(errors='ignore')
                            break
                else:
                    body = raw.get_payload(decode=True).decode(errors='ignore')

                label = classify_email(body)
                emails.append({
                    'subject': subject,
                    'from': sender,
                    'body': body[:200] + "...",
                    'label': label
                })

            mail.logout()
            return render_template('results.html', emails=emails)

        except imaplib.IMAP4.error as e:
            flash(f'IMAP login failed: {str(e)}', 'danger')
            return redirect(url_for('dashboard'))

    return render_template('dashboard.html')

@app.route('/results')
@login_required
def results():
    imap_user = current_user.imap_email
    imap_pass = current_user.imap_password
    selected_date = request.args.get('selected_date')
    parsed_date = datetime.strptime(selected_date, "%Y-%m-%d").strftime("%d-%b-%Y")

    classified_emails = []

    try:
        imap = imaplib.IMAP4_SSL("imap.gmail.com")
        imap.login(imap_user, imap_pass)
        imap.select("inbox")

        status, messages = imap.search(None, f'SINCE "{parsed_date}"')
        email_ids = messages[0].split()

        for mail_id in email_ids:
            res, msg_data = imap.fetch(mail_id, "(RFC822)")
            for response in msg_data:
                if isinstance(response, tuple):
                    msg = email.message_from_bytes(response[1])
                    subject, encoding = decode_header(msg["Subject"])[0]
                    if isinstance(subject, bytes):
                        subject = subject.decode(encoding if encoding else "utf-8")
                    from_ = msg.get("From")
                    body = ""
                    if msg.is_multipart():
                        for part in msg.walk():
                            if part.get_content_type() == "text/plain":
                                try:
                                    body = part.get_payload(decode=True).decode()
                                    break
                                except:
                                    continue
                    else:
                        body = msg.get_payload(decode=True).decode()

                    label = classify_email(body)
                    classified_emails.append({
                        "subject": subject,
                        "from": from_,
                        "body": body[:200] + "...",
                        "label": label
                    })

        imap.logout()
    except Exception as e:
        flash(f"Error reading emails: {e}")
        return redirect(url_for('dashboard'))

    return render_template("results.html", emails=classified_emails, date=selected_date)

if __name__ == '_main_':
    with app.app_context():
        db.create_all()
    app.run(debug=True)