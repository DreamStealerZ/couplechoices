from flask import Flask, render_template, redirect, url_for, request, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.exceptions import abort
from flask_sqlalchemy import SQLAlchemy
import random


def create_app():
    """
    Factory pattern for creating the Flask app. This allows the application
    to be configured and tested more easily. A SQLite database is used by
    default. It stores user accounts, lists of activities, individual
    activities and the relations needed to share lists between users. When
    running for the first time it will automatically create the necessary
    tables.
    """
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY='dev',
        SQLALCHEMY_DATABASE_URI='sqlite:///activity_app.db',
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )

    db = SQLAlchemy(app)

    # Association table for many‑to‑many relationship between users and lists.
    list_shares = db.Table(
        'list_shares',
        db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
        db.Column('activity_list_id', db.Integer, db.ForeignKey('activity_list.id'), primary_key=True)
    )

    class User(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        username = db.Column(db.String(80), unique=True, nullable=False)
        password_hash = db.Column(db.String(120), nullable=False)
        owned_lists = db.relationship('ActivityList', backref='owner', lazy=True)
        shared_lists = db.relationship(
            'ActivityList', secondary=list_shares,
            back_populates='shared_with_users', lazy='dynamic'
        )

        def set_password(self, password: str) -> None:
            self.password_hash = generate_password_hash(password)

        def check_password(self, password: str) -> bool:
            return check_password_hash(self.password_hash, password)

    class ActivityList(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(120), nullable=False)
        owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
        activities = db.relationship('Activity', backref='activity_list', lazy=True, cascade="all, delete-orphan")
        shared_with_users = db.relationship(
            'User', secondary=list_shares,
            back_populates='shared_lists', lazy='dynamic'
        )

        def is_accessible_by(self, user: 'User') -> bool:
            """Check if the given user can access this list."""
            return user == self.owner or user in self.shared_with_users

    class Activity(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(120), nullable=False)
        done = db.Column(db.Boolean, default=False)
        activity_list_id = db.Column(db.Integer, db.ForeignKey('activity_list.id'), nullable=False)

    @app.before_request
    def load_logged_in_user():
        """
        Attach the current user to the global context so templates and
        routes can access it conveniently. If no user is logged in the
        user will be None.
        """
        user_id = session.get('user_id')
        if user_id is None:
            g.user = None
        else:
            g.user = User.query.get(user_id)

    @app.route('/')
    def index():
        """
        Home page. Displays the lists that the current user owns or has
        access to. Provides navigation to create a new list or manage
        existing lists. If the user is not logged in they will be
        redirected to the login page.
        """
        if g.user is None:
            return redirect(url_for('login'))

        owned_lists = g.user.owned_lists
        shared_lists = g.user.shared_lists
        return render_template('index.html', owned_lists=owned_lists, shared_lists=shared_lists)

    @app.route('/register', methods=('GET', 'POST'))
    def register():
        """
        Create a new user account. Users must provide a unique username
        and password. Upon successful registration the user is redirected
        to the login page. Passwords are hashed before storage.
        """
        if request.method == 'POST':
            username = request.form['username']
            password = request.form['password']
            error = None
            if not username:
                error = 'Le nom d’utilisateur est obligatoire.'
            elif not password:
                error = 'Le mot de passe est obligatoire.'
            elif User.query.filter_by(username=username).first() is not None:
                error = 'Le nom d’utilisateur est déjà utilisé.'
            if error is None:
                new_user = User(username=username)
                new_user.set_password(password)
                db.session.add(new_user)
                db.session.commit()
                flash('Compte créé avec succès. Vous pouvez maintenant vous connecter.')
                return redirect(url_for('login'))
            flash(error)
        return render_template('register.html')

    @app.route('/login', methods=('GET', 'POST'))
    def login():
        """
        Log in an existing user. Validates the provided username and
        password. On successful authentication the user’s id is stored in
        the session so subsequent requests recognize them. If already
        logged in a redirect to the home page occurs.
        """
        if g.user:
            return redirect(url_for('index'))
        if request.method == 'POST':
            username = request.form['username']
            password = request.form['password']
            error = None
            user = User.query.filter_by(username=username).first()
            if user is None or not user.check_password(password):
                error = 'Nom d’utilisateur ou mot de passe incorrect.'
            if error is None:
                session.clear()
                session['user_id'] = user.id
                return redirect(url_for('index'))
            flash(error)
        return render_template('login.html')

    @app.route('/logout')
    def logout():
        """
        Log the current user out by clearing the session. The user is then
        redirected to the login page.
        """
        session.clear()
        return redirect(url_for('login'))

    def require_login():
        """Helper function to ensure a user is logged in."""
        if g.user is None:
            return redirect(url_for('login'))

    @app.route('/create_list', methods=('GET', 'POST'))
    def create_list():
        """
        Create a new activity list. The logged in user becomes the owner
        of the list. After creation they are redirected to the list page
        where activities can be added.
        """
        if g.user is None:
            return redirect(url_for('login'))
        if request.method == 'POST':
            name = request.form['name']
            if not name:
                flash('Le nom de la liste est obligatoire.')
            else:
                new_list = ActivityList(name=name, owner=g.user)
                db.session.add(new_list)
                db.session.commit()
                return redirect(url_for('view_list', list_id=new_list.id))
        return render_template('create_list.html')

    def get_list_or_404(list_id: int) -> ActivityList:
        """
        Retrieve a list by id and ensure the current user can access it.
        If the list does not exist or the user has no access a 404 is
        raised. This simplifies repeated access checks throughout the
        route handlers.
        """
        activity_list = ActivityList.query.get_or_404(list_id)
        if not activity_list.is_accessible_by(g.user):
            abort(404)
        return activity_list

    @app.route('/list/<int:list_id>')
    def view_list(list_id):
        """
        Display a specific activity list along with its activities. Shows
        which activities are done and allows toggling their state or
        selecting a random unfinished activity.
        """
        if g.user is None:
            return redirect(url_for('login'))
        activity_list = get_list_or_404(list_id)
        activities = activity_list.activities
        return render_template('view_list.html', activity_list=activity_list, activities=activities)

    @app.route('/list/<int:list_id>/add_activity', methods=('GET', 'POST'))
    def add_activity(list_id):
        """
        Add a new activity to an existing list. The user must own the
        list; shared users cannot add activities. On success the page is
        refreshed and the new activity appears.
        """
        if g.user is None:
            return redirect(url_for('login'))
        activity_list = get_list_or_404(list_id)
        # Only owner can add activities
        if activity_list.owner != g.user:
            abort(403)
        if request.method == 'POST':
            name = request.form['name']
            if not name:
                flash('Le nom de l’activité est obligatoire.')
            else:
                new_activity = Activity(name=name, activity_list=activity_list)
                db.session.add(new_activity)
                db.session.commit()
                return redirect(url_for('view_list', list_id=list_id))
        return render_template('add_activity.html', activity_list=activity_list)

    @app.route('/list/<int:list_id>/toggle_activity/<int:activity_id>', methods=('POST',))
    def toggle_activity(list_id, activity_id):
        """
        Toggle the done state of an activity. All users with access to the
        list will see this change. Shared users may mark items as done.
        """
        if g.user is None:
            return redirect(url_for('login'))
        activity_list = get_list_or_404(list_id)
        activity = Activity.query.get_or_404(activity_id)
        if activity.activity_list != activity_list:
            abort(404)
        # Toggle state
        activity.done = not activity.done
        db.session.commit()
        return redirect(url_for('view_list', list_id=list_id))

    @app.route('/list/<int:list_id>/random')
    def random_activity(list_id):
        """
        Choose a random unfinished activity from the list. If all
        activities are completed a message is flashed. The chosen
        activity is displayed on the list page via a flashed message.
        """
        if g.user is None:
            return redirect(url_for('login'))
        activity_list = get_list_or_404(list_id)
        unfinished = [a for a in activity_list.activities if not a.done]
        if not unfinished:
            flash("Toutes les activités sont terminées !")
        else:
            choice = random.choice(unfinished)
            flash(f"Essayez cette activité : {choice.name}")
        return redirect(url_for('view_list', list_id=list_id))

    @app.route('/list/<int:list_id>/share', methods=('GET', 'POST'))
    def share_list(list_id):
        """
        Allow the owner of a list to share it with another user. A user
        provides the username of the person they wish to share with. If
        the user exists and is not already shared the association is
        recorded.
        """
        if g.user is None:
            return redirect(url_for('login'))
        activity_list = get_list_or_404(list_id)
        if activity_list.owner != g.user:
            abort(403)
        if request.method == 'POST':
            username = request.form['username']
            share_user = User.query.filter_by(username=username).first()
            if share_user is None:
                flash("Utilisateur introuvable.")
            elif share_user == g.user:
                flash("Vous ne pouvez pas partager avec vous-même.")
            elif share_user in activity_list.shared_with_users:
                flash("L’utilisateur a déjà accès à la liste.")
            else:
                activity_list.shared_with_users.append(share_user)
                db.session.commit()
                flash("Liste partagée avec succès.")
                return redirect(url_for('view_list', list_id=list_id))
        return render_template('share_list.html', activity_list=activity_list)

    # Command line command to initialize the database
    @app.cli.command('init-db')
    def init_db_command():
        """
        Clear existing data and create new tables. This can be run via
        ``flask init-db`` on the command line. It will erase any current
        database and start with a fresh one.
        """
        db.drop_all()
        db.create_all()
        print('Database initialized.')

    return app


if __name__ == '__main__':
    app = create_app()
    # Ensure database exists before first request
    with app.app_context():
        db = SQLAlchemy(app)
        db.create_all()
    app.run(host='0.0.0.0', port=5000, debug=True)