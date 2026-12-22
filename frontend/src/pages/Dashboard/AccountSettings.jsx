import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/useAuth';
import api from '../../services/api';
import { parseApiError } from '../../utils/errorUtils';
import './AccountSettings.css';

function AccountSection({ title, summary, onSubmit, children }) {
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      setMessage(await onSubmit(fields));
    } catch (err) {
      setError(parseApiError(err, 'Could not save these changes. Please try again.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="account-section">
      <summary>{title} <span>{summary}</span></summary>
      <form onSubmit={save}>
        <fieldset disabled={busy}>{children}</fieldset>
        {busy && <p role="status">Saving…</p>}
        {message && <p role="status">{message}</p>}
        {error && <p role="alert">{error}</p>}
      </form>
    </details>
  );
}

export default function AccountSettings() {
  const { user, setUser, logout } = useAuth();
  const navigate = useNavigate();
  const [pendingEmail, setPendingEmail] = useState('');

  async function saveProfile(fields) {
    const { data } = await api.put('/accounts/profile/', fields);
    setUser(data);
    return 'Profile saved.';
  }

  async function changeEmail(fields) {
    if (!pendingEmail) {
      const { data } = await api.post('/accounts/request-email-change/', fields);
      setPendingEmail(data.pending_email);
      return data.detail;
    }
    const { data } = await api.post('/accounts/confirm-email-change/', { ...fields, new_email: pendingEmail });
    setUser(data.user);
    setPendingEmail('');
    return data.detail;
  }

  async function changePassword(fields) {
    if (fields.new_password !== fields.new_password2) throw new Error('New passwords must match.');
    await api.post('/accounts/change-password/', fields);
    await logout();
    navigate('/login', { replace: true, state: { passwordChanged: true } });
  }

  return (
    <section className="glass-panel account-options" aria-label="Profile and sign-in">
      <AccountSection title="Personal details" summary={user.full_name} onSubmit={saveProfile}>
        <label>Full name
          <input className="form-input" name="full_name" autoComplete="name" defaultValue={user.full_name} readOnly={user.is_verified} required />
        </label>
        <label>Phone
          <input className="form-input" name="phone" type="tel" autoComplete="tel" maxLength={20} defaultValue={user.phone} readOnly={user.is_verified} />
        </label>
        {user.is_verified
          ? <p>Contact an administrator to change verified details.</p>
          : <button className="btn-primary">Save details</button>}
      </AccountSection>

      <AccountSection title="Email address" summary={user.email} onSubmit={changeEmail}>
        {pendingEmail ? (
          <>
            <label>Code sent to {pendingEmail}
              <input className="form-input" name="otp" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required />
            </label>
            <button className="btn-primary">Confirm address</button>
            <button className="btn-secondary" type="button" onClick={() => setPendingEmail('')}>Use another email</button>
          </>
        ) : (
          <>
            <label>New email
              <input className="form-input" name="new_email" type="email" autoComplete="email" required />
            </label>
            <button className="btn-primary">Send verification code</button>
          </>
        )}
      </AccountSection>

      <AccountSection title="Password" summary="Change password" onSubmit={changePassword}>
        <label>Current password
          <input className="form-input" name="old_password" type="password" autoComplete="current-password" required />
        </label>
        <label>New password
          <input className="form-input" name="new_password" type="password" autoComplete="new-password" minLength={8} required />
        </label>
        <label>Confirm new password
          <input className="form-input" name="new_password2" type="password" autoComplete="new-password" minLength={8} required />
        </label>
        <button className="btn-primary">Save and sign out</button>
      </AccountSection>
    </section>
  );
}
