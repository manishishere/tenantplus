import { useEffect, useState } from 'react';
import api from '../services/api';

export default function PrivatePhoto({ path, alt }) {
  const [src, setSrc] = useState(null);
  useEffect(() => {
    let url;
    const controller = new AbortController();
    api.get(path, { responseType: 'blob', signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(data);
      setSrc(url);
    }).catch(() => {
      if (!controller.signal.aborted) setSrc('');
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);

  if (!src) return <small>{src === null ? 'Loading photo…' : 'Photo unavailable'}</small>;
  return <a href={src} target="_blank" rel="noopener noreferrer">
    <img src={src} alt={alt} width="90" height="90" style={{ borderRadius: 8, objectFit: 'cover' }} />
  </a>;
}
