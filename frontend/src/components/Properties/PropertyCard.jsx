import { BadgeCheck, Heart, MapPin } from 'lucide-react';
import { formatRent, roomTypes } from '../../utils/rentals';
import PropertyMedia from './PropertyMedia';
import './PropertyCard.css';

export default function PropertyCard({ property, onClick, saved, onSave }) {
  if (!property) return null;
  const { title, tole, district, municipality, room_type, verification_status, is_available } = property;
  const location = [tole, municipality || district].filter(Boolean).join(', ');
  const verified = verification_status === 'verified';
  return (
    <article className="rental-card">
      <button className="rental-open" onClick={onClick} type="button">
        <span className="rental-photo">
          <PropertyMedia property={property} />
          <span className="rental-type">{roomTypes[room_type] || 'Home'}</span>
        </span>
        <span className="rental-body">
          <span className="rental-price">{formatRent(property.rent_amount)} <small>/ month</small></span>
          <span className="rental-title">{title}</span>
          <span className="rental-location"><MapPin size={15} />{location || 'Location unavailable'}</span>
          <span className="rental-meta">
            <span>{property.furnishing_status?.replaceAll('_', ' ')}</span>
            {verified && is_available
              ? <span className="rental-verified"><BadgeCheck size={16} /> Verified</span>
              : <span>{verified ? 'Unavailable' : verification_status === 'flagged' ? 'Flagged' : 'Pending review'}</span>}
          </span>
        </span>
      </button>
      {onSave && (
        <button className="rental-heart" aria-pressed={saved}
          aria-label={(saved ? 'Unsave ' : 'Save ') + title} onClick={onSave} type="button">
          <Heart size={19} fill={saved ? 'currentColor' : 'none'} />
        </button>
      )}
    </article>
  );
}
