class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(200))
    imap_email = db.Column(db.String(100))
    imap_password = db.Column(db.String(200))  # NOTE: store encrypted for production
