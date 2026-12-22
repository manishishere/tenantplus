import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../context/useAuth';
import api from '../../services/api';

export default function useSavedProperties() {
  const { user } = useAuth();
  const [savedIds, setSavedIds] = useState([]);
  const [saveError, setSaveError] = useState('');
  const pending = useRef(new Set());
  const tenantId = user?.role === 'tenant' && user.is_email_verified ? user.id : null;

  useEffect(() => {
    let active = true;
    setSavedIds([]);
    if (tenantId) {
      api.get('/properties/saved/').then(({ data }) => {
        if (active) setSavedIds(data.map(entry => entry.property.id));
      }).catch(() => {
        if (active) setSaveError('Could not load your saved homes.');
      });
    }
    return () => { active = false; };
  }, [tenantId]);

  const toggleSaved = async id => {
    if (pending.current.has(id)) return;
    pending.current.add(id);
    setSaveError('');
    try {
      const { data } = await api.post('/properties/' + id + '/save/');
      setSavedIds(ids => data.saved ? [...new Set([...ids, id])] : ids.filter(item => item !== id));
    } catch {
      setSaveError('Could not update your saved homes. Please try again.');
    } finally {
      pending.current.delete(id);
    }
  };
  return { savedIds, saveError, toggleSaved: tenantId ? toggleSaved : null };
}
