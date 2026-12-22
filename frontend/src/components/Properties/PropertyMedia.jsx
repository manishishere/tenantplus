import { useState } from 'react';
import { ImageOff } from 'lucide-react';

export default function PropertyMedia({ property, index = 0 }) {
  const [failed, setFailed] = useState(null);
  const source = property.photos?.[index]?.photo_url || property.first_photo;
  if (!source || source === failed) {
    return <span className="missing-photo"><ImageOff size={22} /> No photo available</span>;
  }
  if (/^data:video\/|\.(mp4|mov|webm)(\?|$)/i.test(source)) {
    return <video src={source} muted playsInline preload="metadata" onError={() => setFailed(source)} />;
  }
  return <img src={source} loading="lazy" alt={property.title} onError={() => setFailed(source)} />;
}
