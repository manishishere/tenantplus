import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight, Building2, ChevronLeft, ChevronRight, House, MapPin, Moon,
  Search, Sun, Wallet, X,
} from 'lucide-react';
import { useAuth } from '../../context/useAuth';
import { useTheme } from '../../context/useTheme';
import PropertyCard from '../../components/Properties/PropertyCard';
import PropertyMedia from '../../components/Properties/PropertyMedia';
import useSavedProperties from '../../components/Properties/useSavedProperties';
import { formatRent, roomTypes } from '../../utils/rentals';
import api from '../../services/api';
import './LandingPage.css';

function RentalDetails({ listing, close }) {
  const { role } = useAuth();
  const dialog = useRef(null);
  const [details, setDetails] = useState(null);
  const [index, setIndex] = useState(0);
  const [error, setError] = useState('');

  useEffect(() => {
    const modal = dialog.current;
    modal.showModal();
    const controller = new AbortController();
    api.get('/properties/' + listing.id + '/', { signal: controller.signal })
      .then(({ data }) => setDetails(data))
      .catch(() => {
        if (!controller.signal.aborted) setError('This listing could not be loaded. Try another home or refresh.');
      });
    return () => {
      controller.abort();
      modal.close();
    };
  }, [listing.id]);

  const count = details?.photos?.length || 0;
  return (
    <dialog className="rental-dialog" ref={dialog} onClose={close} aria-labelledby="home-title"
      onClick={event => { if (event.target === dialog.current) close(); }}>
      <div>
        <div className="rental-gallery">
          <PropertyMedia property={details || listing} index={index} />
          <button type="button" aria-label="Close" className="round-action" onClick={close}><X /></button>
          {count > 1 && (
            <div>
              <button type="button" aria-label="Previous photo" className="round-action"
                onClick={() => setIndex((index + count - 1) % count)}><ChevronLeft /></button>
              <button type="button" aria-label="Next photo" className="round-action"
                onClick={() => setIndex((index + 1) % count)}><ChevronRight /></button>
            </div>
          )}
        </div>
        <div className="rental-info">
          <h2 id="home-title">{listing.title}</h2>
          <span className="rental-location"><MapPin size={16} /> {details?.display_address || listing.fuzzy_address}</span>
          <p>{details?.description || error || 'Loading details…'}</p>
          <div>
            <span className="rental-price">{formatRent(listing.rent_amount)} <small>/ month</small></span>
            {!error && <Link className="home-primary" to={'/dashboard/properties?property=' + listing.id}>
              {role === 'tenant' ? 'Apply now' : role ? 'Open dashboard' : 'Sign in to apply'} <ArrowRight size={17} />
            </Link>}
          </div>
        </div>
      </div>
    </dialog>
  );
}

const noFilters = { search: '', room_type: '', max_rent: '' };

export default function LandingPage() {
  const { user } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { savedIds, toggleSaved, saveError } = useSavedProperties();
  const [filters, setFilters] = useState(noFilters);
  const [query, setQuery] = useState(noFilters);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(null);
  const catalog = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api.get('/properties/', {
      params: { ...query, page, page_size: 6 },
      signal: controller.signal,
    }).then(({ data }) => setResult(data))
      .catch(() => {
        if (!controller.signal.aborted) setError('We couldn’t reach the listings service. Please try again.');
      }).finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [page, query]);

  const updateField = event => setFilters({ ...filters, [event.target.name]: event.target.value });
  const search = event => {
    event.preventDefault();
    setPage(1);
    setQuery({ ...filters, search: filters.search.trim() });
    catalog.current.scrollIntoView({ behavior: 'smooth' });
  };
  const clear = () => {
    setFilters(noFilters);
    setQuery(noFilters);
    setPage(1);
  };
  const movePage = offset => {
    setPage(page + offset);
    catalog.current.scrollIntoView({ behavior: 'smooth' });
  };
  const filtering = Object.values(query).some(Boolean);

  return (
    <div className="home">
      <header className="home-nav home-wrap">
        <Link className="home-brand" to="/"><Building2 size={21} />TenantPlus</Link>
        <nav aria-label="Main navigation">
          <a href="#rentals">Browse rentals</a>
          <a href="#guide">How it works</a>
        </nav>
        <div>
          <button className="round-action" onClick={toggleTheme} aria-label="Toggle theme">
            {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          {user ? <Link to="/dashboard" className="home-primary">Dashboard <ArrowRight size={16} /></Link> : (
            <>
              <Link className="sign-in-link" to="/login">Sign in</Link>
              <Link className="home-primary" to="/register">Get started <ArrowRight size={16} /></Link>
            </>
          )}
        </div>
      </header>
      <main className="home-wrap">
        <section className="home-hero" aria-labelledby="hero-title">
          <h1 id="hero-title">Find your next<br />home in Nepal.</h1>
          <p>Browse verified listings, apply directly to landlords<br className="wide-only" /> and manage your lease in one place.</p>
          <form role="search" onSubmit={search} className="home-search">
            <label>
              <MapPin size={19} /><span>Location</span>
              <input name="search" type="search" placeholder="City, area or district" value={filters.search} onChange={updateField} />
            </label>
            <label>
              <House size={19} /><span>Property type</span>
              <select name="room_type" value={filters.room_type} onChange={updateField}>
                <option value="">All types</option>
                {Object.entries(roomTypes).map(([value, text]) => <option value={value} key={value}>{text}</option>)}
              </select>
            </label>
            <label>
              <Wallet size={19} /><span>Monthly budget</span>
              <select name="max_rent" value={filters.max_rent} onChange={updateField}>
                <option value="">Any budget</option>
                {[10000, 15000, 20000, 30000, 40000, 60000].map(amount => (
                  <option value={amount} key={amount}>Up to {formatRent(amount)}</option>
                ))}
              </select>
            </label>
            <button className="home-primary"><Search size={19} /> Search</button>
          </form>
        </section>
        <section ref={catalog} id="rentals" className="home-catalog" aria-busy={loading}>
          <div className="home-section-head">
            <h2>{filtering ? 'Search results' : 'Available rentals'}</h2>
            {filtering ? <button onClick={clear}>Clear filters <X size={16} /></button>
              : !loading && !error && <span>{result?.count} {result?.count === 1 ? 'listing' : 'listings'}</span>}
          </div>
          {saveError && <p role="alert">{saveError}</p>}
          {loading ? <p className="home-empty" role="status">Loading rentals…</p>
            : error ? <div className="home-empty" role="alert">{error} <button onClick={() => setQuery({ ...query })}>Retry</button></div>
            : !result?.results?.length ? <p className="home-empty">{filtering ? 'No homes match your filters. Try a different location or budget.' : 'No rentals are available yet.'}</p>
            : (
              <div className="home-grid">
                {result.results.map(listing => (
                  <PropertyCard key={listing.id} property={listing} onClick={() => setSelected(listing)}
                    saved={savedIds.includes(listing.id)} onSave={toggleSaved && (() => toggleSaved(listing.id))} />
                ))}
              </div>
            )}
          {!loading && !error && (result?.next || result?.previous) && <div className="home-pages">
            <button disabled={!result.previous} onClick={() => movePage(-1)}>Previous</button>
            <span>Page {page}</span>
            <button disabled={!result.next} onClick={() => movePage(1)}>Next</button>
          </div>}
        </section>
        <section className="home-guide" id="guide">
          <img src="/key_exchange.webp" width="900" height="900" loading="lazy" decoding="async" alt="A landlord handing a tenant the keys to a home" />
          <div>
            <h2>How it works</h2>
            <ol>
              <li><strong>Find a match</strong>Search by location, property type and rent. Sign in as a tenant to save your favorites.</li>
              <li><strong>Apply directly</strong>After identity review, submit your offer. Landlords can compare applications and respond.</li>
              <li><strong>Manage your rental</strong>Review your agreement, download receipts and track maintenance requests from your dashboard.</li>
            </ol>
          </div>
        </section>
      </main>
      <footer className="home-wrap"><strong>TenantPlus</strong><a href="#rentals">Browse rentals ↑</a></footer>
      {selected && <RentalDetails listing={selected} close={() => setSelected(null)} />}
    </div>
  );
}
