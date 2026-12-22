import { useEffect, useState } from 'react';
import { Camera, Flag, Save, X } from 'lucide-react';
import api from '../../services/api';
import { listAll } from '../../services/list';

const categories = ['Walls & paint', 'Plumbing & taps', 'Electrical fittings', 'Doors & locks', 'Flooring & tiles'];
const emptyItems = categories.map((_, index) => ({
  id: index + 1, status: 'good', notes: '', isContested: false, photoUrl: null,
}));

function Checklist({ agreement, phase, dirty, setDirty }) {
  const path = '/inspections/checklists/' + agreement + '/' + phase + '/';
  const [items, setItems] = useState(null);
  const [error, setError] = useState('');
  const [lastSaved, setLastSaved] = useState(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);

  useEffect(() => {
    let active = true;
    api.get(path).then(({ data }) => {
      if (!active) return;
      setItems(data.items.length ? data.items : emptyItems);
      setLastSaved(data.updated_at);
    }).catch(() => {
      if (active) setError('Could not load this checklist. Refresh and try again.');
    });
    return () => { active = false; };
  }, [path]);

  const update = (id, fields) => {
    setItems(rows => rows.map(item => item.id === id ? { ...item, ...fields } : item));
    setDirty(true);
    setError('');
  };

  const attach = (id, file) => {
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 1024 * 1024) {
      setError('Choose a JPEG, PNG or WebP photo up to 1 MB.');
      return;
    }
    setBusy(true);
    const reader = new FileReader();
    reader.onload = () => update(id, { photoUrl: reader.result });
    reader.onerror = () => setError('Could not read the photo.');
    reader.onloadend = () => setBusy(false);
    reader.readAsDataURL(file);
  };

  const save = async event => {
    event.preventDefault();
    const missing = items.find(item => item.status === 'damaged' && !item.photoUrl);
    if (missing) {
      setError('Please attach a photo for ' + categories[missing.id - 1] + '.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const { data } = await api.put(path, { items });
      setLastSaved(data.updated_at);
      setDirty(false);
    } catch {
      setError('Could not save. Check your photos and connection, then try again.');
    } finally {
      setBusy(false);
    }
  };

  if (!items) return <p role="status">{error || 'Loading checklist…'}</p>;
  return (
    <form className="glass-panel inspection-form" onSubmit={save}>
      <div className="inspection-line">
        <h2>{phase === 'move_in' ? 'Move-in baseline' : 'Move-out review'}</h2>
        <span role="status">{dirty ? 'Unsaved changes' : lastSaved ? 'Saved ' + new Date(lastSaved).toLocaleString() : 'New checklist'}</span>
      </div>
      <p>Attach a photo for damaged items. Flag anything you want to discuss with the other party.</p>
      <fieldset disabled={busy}>
        {items.map(item => {
          const label = categories[item.id - 1];
          return (
            <div key={item.id} className="inspection-item">
              <div className="inspection-line">
                <strong>{label}</strong>
                <select className="form-input" aria-label={label + ' condition'} value={item.status}
                  onChange={event => update(item.id, { status: event.target.value })}>
                  <option value="good">Good</option>
                  <option value="fair">Normal wear</option>
                  <option value="damaged">Damaged</option>
                </select>
                <button className="btn-secondary" type="button" aria-pressed={item.isContested}
                  onClick={() => update(item.id, { isContested: !item.isContested })}>
                  <Flag size={15} /> {item.isContested ? 'Flagged' : 'Flag'}
                </button>
              </div>
              <div className="inspection-line">
                <input className="form-input" placeholder="Condition notes" aria-label={label + ' notes'} maxLength={1000}
                  value={item.notes} onChange={event => update(item.id, { notes: event.target.value })} />
                {item.photoUrl ? (
                  <>
                    <button type="button" aria-label="Preview photo" onClick={() => setPreview(item.photoUrl)}>
                      <img src={item.photoUrl} alt={label} width="50" height="40" />
                    </button>
                    <button className="btn-secondary" type="button" aria-label="Remove photo" onClick={() => update(item.id, { photoUrl: null })}><X size={16} /></button>
                  </>
                ) : (
                  <label className="btn-secondary"><Camera size={16} /> Add photo
                    <input type="file" accept="image/jpeg,image/png,image/webp" onChange={event => attach(item.id, event.target.files[0])} />
                  </label>
                )}
              </div>
            </div>
          );
        })}
      </fieldset>
      {preview && <button type="button" className="inspection-preview" onClick={() => setPreview(null)}><img src={preview} alt="Inspection photo" /> Close</button>}
      {error && <p role="alert">{error}</p>}
      <button className="btn-primary btn-blue" disabled={busy}><Save size={16} /> {busy ? 'Working…' : 'Save checklist'}</button>
      {lastSaved && !dirty && <span role="status">Checklist saved</span>}
    </form>
  );
}

export default function InspectionChecklist() {
  const [dirty, setDirty] = useState(false);
  const [agreements, setAgreements] = useState([]);
  const [agreement, setAgreement] = useState('');
  const [phase, setPhase] = useState('move_in');
  const [message, setMessage] = useState('Loading agreements…');

  useEffect(() => {
    listAll('/agreements/').then(rows => {
      const eligible = rows.filter(row => ['active', 'expired', 'terminated'].includes(row.status));
      setAgreements(eligible);
      setAgreement(eligible[0]?.id || '');
      setMessage('Your checklist will be available once you have an active lease.');
    }).catch(() => setMessage('Could not load your agreements. Please try again.'));
  }, []);

  const switchList = action => {
    if (dirty && !window.confirm('Discard your unsaved checklist changes?')) return;
    setDirty(false);
    action();
  };

  return (
    <div className="inspection-page">
      <h1>Property inspections</h1>
      <p>Keep private notes for each lease. Your move-in and move-out checklists are saved separately.</p>
      {agreement ? <>
        <div className="inspection-line">
          <select className="form-input" aria-label="Lease" value={agreement}
            onChange={event => switchList(() => setAgreement(event.target.value))}>
            {agreements.map(row => <option key={row.id} value={row.id}>{row.property.title} · {row.start_date}</option>)}
          </select>
          {['move_in', 'move_out'].map(value => (
            <button key={value} type="button" className={phase === value ? 'btn-primary btn-blue' : 'btn-secondary'}
              aria-pressed={phase === value} onClick={() => phase !== value && switchList(() => setPhase(value))}>
              {value === 'move_in' ? 'Move in' : 'Move out'}
            </button>
          ))}
        </div>
        <Checklist key={agreement + phase} agreement={agreement} phase={phase} dirty={dirty} setDirty={setDirty} />
      </> : <p role="status">{message}</p>}
    </div>
  );
}
