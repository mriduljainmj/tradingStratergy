"""Auth hardening: login throttling, session survival on password change, OAuth state, cleanup."""
import unittest
import uuid
from unittest.mock import patch

import test_dashboard as fixtures   # first: temp DATABASE_URL before anything imports db


class AuthSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.DashboardSmokeTests.setUpClass()
        cls.client = fixtures.DashboardSmokeTests.client

    def _user(self):
        tag = uuid.uuid4().hex[:10]
        email, password = f'{tag}@example.test', 'CorrectHorse123'
        r = self.client.post('/api/auth/register', json=dict(email=email, username='u' + tag, password=password))
        self.assertEqual(r.status_code, 201, r.json)
        return email, password, {'Authorization': 'Bearer ' + r.json['token']}

    def test_repeated_failures_lock_the_account_but_not_others(self):
        email, password, _ = self._user()
        for _ in range(8):
            self.assertEqual(self.client.post('/api/auth/login', json=dict(email=email, password='wrong-pass')).status_code, 401)
        locked = self.client.post('/api/auth/login', json=dict(email=email, password=password))
        self.assertEqual(locked.status_code, 429)             # even the right password is refused
        self.assertIn('Retry-After', locked.headers)
        other_email, other_pw, _ = self._user()
        self.assertEqual(self.client.post('/api/auth/login', json=dict(email=other_email, password=other_pw)).status_code, 200)

    def test_success_resets_the_failure_count(self):
        email, password, _ = self._user()
        for _ in range(5):
            self.client.post('/api/auth/login', json=dict(email=email, password='wrong-pass'))
        self.assertEqual(self.client.post('/api/auth/login', json=dict(email=email, password=password)).status_code, 200)
        for _ in range(5):   # would exceed the limit if the earlier 5 still counted
            self.assertEqual(self.client.post('/api/auth/login', json=dict(email=email, password='wrong-pass')).status_code, 401)

    def test_unknown_email_is_indistinguishable_from_a_wrong_password(self):
        r = self.client.post('/api/auth/login', json=dict(email='nobody-%s@example.test' % uuid.uuid4().hex[:6], password='whatever123'))
        self.assertEqual((r.status_code, r.json['error']), (401, 'Invalid email or password.'))

    def test_password_change_keeps_current_session_and_revokes_the_old_token(self):
        email, password, old = self._user()
        r = self.client.post('/api/auth/profile', headers=old, json=dict(old_password=password, new_password='BrandNewPass456'))
        self.assertEqual(r.status_code, 200)
        fresh = {'Authorization': 'Bearer ' + r.json['token']}
        self.assertEqual(self.client.get('/api/auth/me', headers=fresh).status_code, 200)
        self.assertEqual(self.client.get('/api/auth/me', headers=old).status_code, 401)
        self.assertEqual(self.client.post('/api/auth/login', json=dict(email=email, password='BrandNewPass456')).status_code, 200)

    def test_ordinary_profile_edit_does_not_issue_a_token(self):
        _, _, h = self._user()
        r = self.client.post('/api/auth/profile', headers=h, json=dict(display_name='Zed'))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('token', r.json)

    def test_duplicate_registration_is_a_clean_400(self):
        email, password, _ = self._user()
        r = self.client.post('/api/auth/register', json=dict(email=email, username='another' + uuid.uuid4().hex[:6], password=password))
        self.assertEqual(r.status_code, 400)

    def _callback(self, state_in_session, state_in_url):
        _, _, _ = self._user()
        with self.client.session_transaction() as s:
            s['kite_oauth_uid'] = 1
            if state_in_session:
                s['kite_oauth_state'] = state_in_session
        url = '/kite/callback?status=success&request_token=abc' + (f'&state={state_in_url}' if state_in_url else '')
        return self.client.get(url)

    def test_kite_callback_rejects_missing_or_wrong_state(self):
        for in_session, in_url in (('good', None), ('good', 'evil'), (None, 'good')):
            r = self._callback(in_session, in_url)
            self.assertEqual(r.status_code, 302)
            self.assertIn('could+not+be+verified', r.headers['Location'], (in_session, in_url))

    def test_kite_callback_accepts_matching_state(self):
        r = self._callback('good', 'good')
        self.assertNotIn('could+not+be+verified', r.headers['Location'])

    def test_non_admin_must_save_own_kite_key_before_login(self):
        _, _, h = self._user()
        me = self.client.get('/api/auth/me', headers=h).json['user']
        self.assertEqual(me['kite_key_source'], 'missing')
        r = self.client.get('/api/auth/kite-login-url', headers=h)
        self.assertEqual(r.status_code, 400)
        self.assertIn('own Kite API key', r.json['error'])
        self.client.post('/api/auth/kite-credentials', headers=h, json=dict(api_key='k' * 10, api_secret='s' * 10))
        me = self.client.get('/api/auth/me', headers=h).json['user']
        self.assertEqual(me['kite_key_source'], 'own')

    def test_kite_login_url_carries_a_one_time_state(self):
        _, _, h = self._user()
        self.client.post('/api/auth/kite-credentials', headers=h, json=dict(api_key='k' * 10, api_secret='s' * 10))
        r = self.client.get('/api/auth/kite-login-url', headers=h)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertIn('redirect_params=state%3D', r.json['login_url'])
        with self.client.session_transaction() as s:
            self.assertTrue(s.get('kite_oauth_state'))

    def test_callback_error_text_cannot_inject_query_parameters(self):
        _, _, h = self._user()
        self.client.post('/api/auth/kite-credentials', headers=h, json=dict(api_key='k' * 10, api_secret='s' * 10))
        self.client.get('/api/auth/kite-login-url', headers=h)
        with self.client.session_transaction() as s:
            state = s['kite_oauth_state']
        with patch('kiteconnect.KiteConnect.generate_session', side_effect=Exception('bad&kite_ok=1#x')):
            r = self.client.get(f'/kite/callback?status=success&request_token=abc&state={state}')
        loc = r.headers['Location']
        self.assertNotIn('&kite_ok=1', loc)
        self.assertIn('%26kite_ok%3D1', loc)

    def test_changing_api_key_discards_the_token_issued_for_the_old_key(self):
        _, _, h = self._user()
        self.client.post('/api/auth/kite-credentials', headers=h, json=dict(api_key='old' * 4, api_secret='s' * 10))
        from db.database import SessionLocal
        from db.models import User
        import datetime
        uid = self.client.get('/api/auth/me', headers=h).json['user']['id']
        from execution.broker import encrypt_token
        with SessionLocal() as db:
            u = db.get(User, uid)
            u.kite_access_token_enc, u.kite_token_date = encrypt_token('tok'), datetime.date.today()
            db.commit()
        self.client.post('/api/auth/kite-credentials', headers=h, json=dict(api_key='old' * 4, api_secret='t' * 10))
        with SessionLocal() as db:
            self.assertIsNotNone(db.get(User, uid).kite_access_token_enc)      # same key: token kept
        self.client.post('/api/auth/kite-credentials', headers=h, json=dict(api_key='new' * 4, api_secret='s' * 10))
        with SessionLocal() as db:
            self.assertIsNone(db.get(User, uid).kite_access_token_enc)         # new key: token dropped

    def test_account_deletion_removes_open_position_records(self):
        _, _, h = self._user()
        uid = self.client.get('/api/auth/me', headers=h).json['user']['id']
        from db.open_positions import load_open_position, save_open_position
        save_open_position(uid, 'EQUITY', 5, 'PAPER', 'ABC', 'LONG', 1, 100.0)
        self.assertEqual(self.client.delete('/api/auth/account', headers=h).status_code, 200)
        self.assertIsNone(load_open_position(uid, 'EQUITY', 5, 'PAPER'))


if __name__ == '__main__':
    unittest.main()
