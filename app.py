from flask import Flask, render_template, redirect, url_for, request, flash, session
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
try:
    nltk.download('stopwords', quiet=True)
    nltk.download('wordnet', quiet=True)
    nltk.download('punkt', quiet=True)
    stop_words = set(stopwords.words('english'))
    lemmatizer = WordNetLemmatizer()
except:
    stop_words = set()
    lemmatizer = None

# Flask setup
app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-this-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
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
    imap_password = db.Column(db.String(200))

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Fixed Email Analysis Model with proper column names
class EmailAnalysis(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    analysis_date = db.Column(db.DateTime, default=datetime.utcnow)
    search_date = db.Column(db.String(20))
    total_emails = db.Column(db.Integer, default=0)
    safe_emails = db.Column(db.Integer, default=0)
    rude_emails = db.Column(db.Integer, default=0)
    toxic_emails = db.Column(db.Integer, default=0)

# Individual Email Records Model (NEW)
class EmailRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    analysis_id = db.Column(db.Integer, db.ForeignKey('email_analysis.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    subject = db.Column(db.Text)
    sender = db.Column(db.String(200))
    date_received = db.Column(db.String(100))
    body = db.Column(db.Text)
    classification = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# Preprocessing
def preprocess_text(text):
    if not text or lemmatizer is None:
        return text
    
    text = text.lower()
    text = re.sub(r'<.*?>', '', text)  # Remove HTML tags
    text = re.sub(r'http\S+|www\S+', '', text)  # Remove URLs
    text = re.sub(r'\S+@\S+', '', text)  # Remove emails
    text = re.sub(r'\d+', '', text)  # Remove numbers
    text = text.translate(str.maketrans('', '', string.punctuation))  # Remove punctuation
    
    try:
        tokens = nltk.word_tokenize(text)
        cleaned = [lemmatizer.lemmatize(word) for word in tokens if word not in stop_words and len(word) > 2]
        return ' '.join(cleaned)
    except:
        return text

# Enhanced Classification with more comprehensive keywords
def classify_email(text):
    if not text:
        return "Safe"
    
    text = preprocess_text(text)
    text_lower = text.lower()
    
    # Enhanced Toxic keywords - severe negative language
    toxic_keywords = [
        "idiot", "stupid", "shut up", "hate", "nonsense", "moron", "dumb", 
        "pathetic", "useless", "worthless", "garbage", "trash", "fool", 
        "loser", "incompetent", "disgrace", "awful", "terrible", "damn",
        "hell", "shit", "fuck", "bitch", "bastard", "asshole", "screw you",
        "go to hell", "piece of shit", "son of a bitch"
    ]
    
    # Enhanced Rude keywords - unprofessional but less severe
    rude_keywords = [
        "not happy", "unhappy", "unacceptable", "poor", "rude", "disrespect", 
        "disappointed", "unsatisfied", "frustrated", "annoyed", "upset", 
        "complain", "complaint", "dissatisfied", "unreasonable", "ridiculous",
        "outrageous", "appalling", "shocking", "disgraceful", "unprofessional",
        "incompetent", "lazy", "careless", "irresponsible", "waste of time",
        "fed up", "sick of", "tired of", "had enough"
    ]
    
    # Professional complaint phrases (still rude but common in business)
    professional_rude_phrases = [
        "not satisfied", "below expectations", "poor quality", "delayed response",
        "lack of communication", "failed to deliver", "substandard service",
        "breach of contract", "violation of terms", "legal action",
        "escalate this matter", "speak to your manager", "file a complaint"
    ]
    
    # Check for toxic content first (most severe)
    if any(keyword in text_lower for keyword in toxic_keywords):
        return "Toxic"
    
    # Check for rude content
    elif any(keyword in text_lower for keyword in rude_keywords):
        return "Rude"
    
    # Check for professional complaint phrases
    elif any(phrase in text_lower for phrase in professional_rude_phrases):
        return "Rude"
    
    # Common rude phrases
    rude_phrases = [
        "not happy with", "i'm not happy", "im not happy", "very disappointed",
        "extremely disappointed", "poor service", "bad service", "worst service",
        "unacceptable behavior", "unacceptable service", "this is ridiculous",
        "this is outrageous", "i demand", "i want my money back", "total disaster",
        "complete failure", "absolutely terrible", "worst experience"
    ]
    
    if any(phrase in text_lower for phrase in rude_phrases):
        return "Rude"
    
    return "Safe"

# Enhanced email body extraction
def get_email_body(message):
    """Extract email body with better handling of different email formats"""
    body = ""
    
    if message.is_multipart():
        for part in message.walk():
            content_type = part.get_content_type()
            content_disposition = str(part.get("Content-Disposition", ""))
            
            if "attachment" in content_disposition:
                continue
                
            if content_type == "text/plain":
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or 'utf-8'
                        body += payload.decode(charset, errors='ignore')
                except Exception as e:
                    print(f"Error decoding text/plain: {e}")
                    continue
                    
            elif content_type == "text/html" and not body:
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or 'utf-8'
                        html_body = payload.decode(charset, errors='ignore')
                        body += re.sub(r'<[^>]+>', '', html_body)
                except Exception as e:
                    print(f"Error decoding text/html: {e}")
                    continue
    else:
        try:
            payload = message.get_payload(decode=True)
            if payload:
                charset = message.get_content_charset() or 'utf-8'
                body = payload.decode(charset, errors='ignore')
                
                if message.get_content_type() == "text/html":
                    body = re.sub(r'<[^>]+>', '', body)
        except Exception as e:
            print(f"Error decoding simple message: {e}")
            body = str(message.get_payload())
    
    # Clean up the body text
    body = body.strip()
    body = re.sub(r'\n\s*\n', '\n\n', body)
    
    return body

def decode_subject(subject):
    """Properly decode email subject"""
    if subject:
        try:
            decoded_parts = decode_header(subject)
            decoded_subject = ""
            for part, encoding in decoded_parts:
                if isinstance(part, bytes):
                    if encoding:
                        decoded_subject += part.decode(encoding, errors='ignore')
                    else:
                        decoded_subject += part.decode('utf-8', errors='ignore')
                else:
                    decoded_subject += str(part)
            return decoded_subject
        except Exception as e:
            print(f"Error decoding subject: {e}")
            return subject
    return "(No Subject)"

@app.route('/')
def home():
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        
        # Check if user already exists
        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            flash('Email already registered. Please log in.', 'warning')
            return redirect(url_for('login'))
            
        hashed_pw = generate_password_hash(password)
        user = User(email=email, password=hashed_pw)
        
        try:
            db.session.add(user)
            db.session.commit()
            flash('Registered successfully. Please log in.', 'success')
            return redirect(url_for('login'))
        except Exception as e:
            db.session.rollback()
            flash('Registration failed. Please try again.', 'danger')
            
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        user = User.query.filter_by(email=email).first()
        
        if user and check_password_hash(user.password, password):
            login_user(user)
            # Clear any existing session data
            session.pop('email_analysis', None)
            flash('Logged in successfully!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password.', 'danger')
            
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('login'))

@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    if request.method == 'POST':
        imap_email = request.form.get('imap_email')
        imap_password = request.form.get('imap_password')
        date_str = request.form.get('date')

        # Validation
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
            # Connect to Gmail
            mail = imaplib.IMAP4_SSL('imap.gmail.com')
            mail.login(imap_email, imap_password)
            mail.select('inbox')

            # Search for emails
            status, email_ids = mail.search(None, f'SINCE {search_date}')
            if status != 'OK':
                flash('Failed to search emails.', 'danger')
                return redirect(url_for('dashboard'))

            email_ids = email_ids[0].split()
            if not email_ids:
                flash(f'No emails found for the date: {date_str}', 'info')
                return redirect(url_for('dashboard'))

            emails = []
            safe_count = 0
            rude_count = 0
            toxic_count = 0
            
            print(f"Processing {len(email_ids)} emails...")

            # Process emails (limit to 50 for performance)
            for i, e_id in enumerate(email_ids[:50]):
                try:
                    status, data = mail.fetch(e_id, '(RFC822)')
                    if status != 'OK':
                        continue

                    raw_email = email.message_from_bytes(data[0][1])
                    
                    subject = decode_subject(raw_email.get('Subject'))
                    sender = raw_email.get('From', '(Unknown Sender)')
                    date_received = raw_email.get('Date', 'Unknown Date')
                    body = get_email_body(raw_email)
                    
                    if not body.strip():
                        body = "(No readable content found)"
                        label = "Safe"
                    else:
                        # Combine subject and body for classification
                        full_text = f"{subject} {body}"
                        label = classify_email(full_text)
                    
                    # Truncate body for display
                    display_body = body[:500] + "..." if len(body) > 500 else body
                    
                    # Count classifications
                    if label == "Safe":
                        safe_count += 1
                    elif label == "Rude":
                        rude_count += 1
                    elif label == "Toxic":
                        toxic_count += 1
                    
                    emails.append({
                        'subject': subject,
                        'from': sender,
                        'date': date_received,
                        'body': display_body,
                        'full_body': body,
                        'label': label
                    })
                    
                    print(f"Processed email {i+1}: {label}")
                    
                except Exception as e:
                    print(f"Error processing email {i+1}: {e}")
                    continue

            mail.logout()
            
            if not emails:
                flash('No readable emails found for the specified date.', 'warning')
                return redirect(url_for('dashboard'))
            
            total_count = len(emails)
            
            # Store in database FIRST, then session
            try:
                # Create main analysis record
                analysis_record = EmailAnalysis(
                    user_id=current_user.id,
                    search_date=date_str,
                    total_emails=total_count,
                    safe_emails=safe_count,
                    rude_emails=rude_count,
                    toxic_emails=toxic_count
                )
                db.session.add(analysis_record)
                db.session.flush()  # This gets the ID without committing
                
                # Store individual email records
                for email_data in emails:
                    email_record = EmailRecord(
                        analysis_id=analysis_record.id,
                        user_id=current_user.id,
                        subject=email_data['subject'],
                        sender=email_data['from'],
                        date_received=email_data['date'],
                        body=email_data['full_body'],
                        classification=email_data['label']
                    )
                    db.session.add(email_record)
                
                db.session.commit()
                print("Analysis and email records saved to database successfully")
                
            except Exception as e:
                print(f"Database save error: {e}")
                db.session.rollback()
                # Continue anyway, we'll use session data
            
            # Store comprehensive analysis data in session
            session['email_analysis'] = {
                'emails': emails,
                'total_emails': total_count,
                'safe_emails': safe_count,
                'rude_emails': rude_count,
                'toxic_emails': toxic_count,
                'analysis_date': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'search_date': date_str,
                'imap_email': imap_email,
                'date_analyzed': date_obj.strftime('%B %d, %Y')
            }
            
            print(f"Analysis complete: Total={total_count}, Safe={safe_count}, Rude={rude_count}, Toxic={toxic_count}")
            flash(f'Successfully analyzed {total_count} emails!', 'success')
            
            return render_template('results.html', 
                                 emails=emails, 
                                 safe_count=safe_count, 
                                 rude_count=rude_count, 
                                 toxic_count=toxic_count, 
                                 total_count=total_count)

        except imaplib.IMAP4.error as e:
            flash(f'Email login failed. Please check your credentials and enable "App Passwords" for Gmail.', 'danger')
            print(f"IMAP Error: {e}")
            return redirect(url_for('dashboard'))
        except Exception as e:
            flash(f'An error occurred: {str(e)}', 'danger')
            print(f"General Error: {e}")
            return redirect(url_for('dashboard'))

    return render_template('dashboard.html')

@app.route('/analytics')
@login_required
def analytics_dashboard():
    """Enhanced Analytics Dashboard with comprehensive insights"""
    
    print("Analytics route accessed")
    print(f"Current user ID: {current_user.id}")
    print(f"Session keys: {list(session.keys())}")
    
    # Initialize default values
    analysis_data = None
    emails = []
    
    # Try to get analysis data from session first (most recent analysis)
    if 'email_analysis' in session:
        print("Found email analysis data in session")
        analysis_data = session['email_analysis']
        emails = analysis_data.get('emails', [])
    else:
        print("No email analysis data in session, checking database...")
        
        # Try to get the latest analysis from database
        latest_analysis = EmailAnalysis.query.filter_by(
            user_id=current_user.id
        ).order_by(EmailAnalysis.analysis_date.desc()).first()
        
        if latest_analysis:
            print(f"Found database record with ID: {latest_analysis.id}")
            
            # Get individual email records for this analysis
            email_records = EmailRecord.query.filter_by(
                analysis_id=latest_analysis.id,
                user_id=current_user.id
            ).all()
            
            # Convert email records to the format expected by the template
            emails = []
            for record in email_records:
                emails.append({
                    'subject': record.subject or '(No Subject)',
                    'from': record.sender or '(Unknown Sender)',
                    'date': record.date_received or 'Unknown Date',
                    'body': record.body[:500] + "..." if record.body and len(record.body) > 500 else record.body or '',
                    'full_body': record.body or '',
                    'label': record.classification or 'Safe'
                })
            
            # Reconstruct session data from database
            analysis_data = {
                'total_emails': latest_analysis.total_emails,
                'safe_emails': latest_analysis.safe_emails,
                'rude_emails': latest_analysis.rude_emails,
                'toxic_emails': latest_analysis.toxic_emails,
                'analysis_date': latest_analysis.analysis_date.strftime('%Y-%m-%d %H:%M:%S'),
                'search_date': latest_analysis.search_date or 'Unknown',
                'emails': emails,
                'date_analyzed': datetime.strptime(latest_analysis.search_date, '%Y-%m-%d').strftime('%B %d, %Y') if latest_analysis.search_date else 'Unknown'
            }
            
            print(f"Reconstructed analysis data from database: {len(emails)} emails found")
        else:
            print("No analysis found in database either")
            flash('No email analysis data found. Please analyze some emails first.', 'warning')
            return redirect(url_for('dashboard'))
    
    if not analysis_data:
        flash('No email analysis data found. Please analyze some emails first.', 'warning')
        return redirect(url_for('dashboard'))
    
    # Extract data with defaults
    total_emails = analysis_data.get('total_emails', 0)
    safe_emails = analysis_data.get('safe_emails', 0)
    rude_emails = analysis_data.get('rude_emails', 0)
    toxic_emails = analysis_data.get('toxic_emails', 0)
    analysis_date = analysis_data.get('analysis_date', 'Unknown')
    search_date = analysis_data.get('search_date', 'Unknown')
    
    print(f"Final data: Total={total_emails}, Safe={safe_emails}, Rude={rude_emails}, Toxic={toxic_emails}")
    
    # Calculate additional metrics for CRM/HR teams
    if total_emails > 0:
        safe_percentage = (safe_emails / total_emails) * 100
        rude_percentage = (rude_emails / total_emails) * 100
        toxic_percentage = (toxic_emails / total_emails) * 100
        threat_level = "LOW" if (rude_emails + toxic_emails) / total_emails < 0.1 else \
                      "MEDIUM" if (rude_emails + toxic_emails) / total_emails < 0.3 else "HIGH"
    else:
        safe_percentage = rude_percentage = toxic_percentage = 0
        threat_level = "UNKNOWN"
    
    # Professional insights for CRM/HR teams
    insights = {
        'threat_level': threat_level,
        'safety_score': safe_percentage,
        'risk_emails': rude_emails + toxic_emails,
        'response_priority': 'HIGH' if toxic_emails > 0 else 'MEDIUM' if rude_emails > 0 else 'LOW'
    }
    
    return render_template(
        'analytics_dashboard.html',
        total_emails=total_emails,
        safe_emails=safe_emails,
        rude_emails=rude_emails,
        toxic_emails=toxic_emails,
        analysis_date=analysis_date,
        search_date=search_date,
        emails=emails,
        insights=insights,
        safe_percentage=safe_percentage,
        rude_percentage=rude_percentage,
        toxic_percentage=toxic_percentage
    )

@app.route('/clear-analysis')
@login_required
def clear_analysis():
    """Clear current analysis data"""
    session.pop('email_analysis', None)
    flash('Analysis data cleared. You can start a new analysis.', 'info')
    return redirect(url_for('dashboard'))

@app.errorhandler(404)
def not_found_error(error):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return render_template('500.html'), 500

# Enhanced database initialization and migration
def init_database():
    """Initialize database with proper error handling"""
    try:
        print("Creating database tables...")
        db.create_all()
        print("Database tables created successfully!")
        
        # Verify tables were created
        inspector = db.inspect(db.engine)
        tables = inspector.get_table_names()
        print(f"Created tables: {tables}")
        
        # Verify EmailAnalysis table structure
        if 'email_analysis' in tables:
            columns = [col['name'] for col in inspector.get_columns('email_analysis')]
            print(f"EmailAnalysis columns: {columns}")
        
        if 'email_record' in tables:
            columns = [col['name'] for col in inspector.get_columns('email_record')]
            print(f"EmailRecord columns: {columns}")
        
        return True
        
    except Exception as e:
        print(f"Database initialization error: {e}")
        return False

if __name__ == '__main__':
    try:
        with app.app_context():
            # Initialize database
            success = init_database()
            if not success:
                print("Database initialization failed!")
                exit(1)
        
        print("Starting Flask application...")
        app.run(debug=True, host='0.0.0.0', port=5000)
        
    except KeyboardInterrupt:
        print("\nApplication stopped by user")
    except Exception as e:
        print(f"Application error: {e}")
        print("Please check your database and configuration")
    finally:
        print("Shutting down...")