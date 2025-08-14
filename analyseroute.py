from imapclient import IMAPClient
import email
from datetime import datetime
from email.header import decode_header
import joblib

@app.route('/analyze', methods=['GET', 'POST'])
@login_required
def analyze():
    if request.method == 'POST':
        selected_date = request.form['date']
        model = joblib.load('model/classifier_model.pkl')

        server = IMAPClient('imap.gmail.com', ssl=True)
        server.login(current_user.imap_email, current_user.imap_password)
        server.select_folder('INBOX')

        # Format date for IMAP
        imap_date = datetime.strptime(selected_date, '%Y-%m-%d').strftime('%d-%b-%Y')
        messages = server.search(['SINCE', imap_date])

        classified_emails = []

        for uid, message_data in server.fetch(messages, ['RFC822']).items():
            raw_email = message_data[b'RFC822']
            msg = email.message_from_bytes(raw_email)
            subject, encoding = decode_header(msg['Subject'])[0]
            subject = subject.decode(encoding) if isinstance(subject, bytes) else subject
            sender = msg['From']
            body = ""

            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == 'text/plain':
                        body = part.get_payload(decode=True).decode(errors='ignore')
                        break
            else:
                body = msg.get_payload(decode=True).decode(errors='ignore')

            prediction = model.predict([body])[0]
            classified_emails.append({
                'subject': subject,
                'from': sender,
                'body': body[:300],
                'label': prediction
            })

        return render_template('results.html', emails=classified_emails)

    return redirect(url_for('dashboard'))
