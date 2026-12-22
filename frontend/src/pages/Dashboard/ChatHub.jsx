import { useState, useEffect, useRef, useCallback } from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../../context/useAuth';
import api from '../../services/api';
import { listAll } from '../../services/list';
import { MessageSquare, Send, Search, Building2, FileText, Wrench, CheckCheck, Lock } from 'lucide-react';

export default function ChatHub() {
  const { user } = useAuth();
  const location = useLocation();
  const [conversations, setConversations] = useState([]);
  const [selectedId, setSelectedId] = useState(location.state?.conversationId);
  const [error, setError] = useState('');
  const activeConversation = conversations.find(c => c.id === selectedId) || conversations[0];
  const conversationId = activeConversation?.id;
  const [messages, setMessages] = useState([]);
  const [newMessage, setNewMessage] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const messagesEndRef = useRef(null);

  const fetchConversations = useCallback(async () => {
    try {
      const rows = await listAll('/chat/conversations/');
      setConversations(rows);
      setSelectedId(current => rows.some(c => c.id === current) ? current : rows[0]?.id);
    } catch {
      setError('Could not load your conversations. Please reload to try again.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  useEffect(() => {
    if (!conversationId) return;
    const controller = new AbortController();
    let timer;
    const readMessages = async () => {
      try {
        const { data } = await api.get('/chat/conversations/' + conversationId + '/messages/', {
          signal: controller.signal
        });
        if (controller.signal.aborted) return;
        setMessages(data.results || data);
        setError('');
        await fetchConversations();
      } catch {
        if (!controller.signal.aborted) setError('Unable to refresh messages. Retrying…');
      }
      if (!controller.signal.aborted) timer = setTimeout(readMessages, 4000);
    };
    readMessages();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [conversationId, fetchConversations]);

  const lastMessageId = messages.at(-1)?.id;
  useEffect(() => {
    if (lastMessageId) messagesEndRef.current?.scrollIntoView({ block: 'nearest' });
  }, [lastMessageId]);

  const handleSendMessage = async (event) => {
    event.preventDefault();
    if (!newMessage.trim() || !conversationId || sending) return;
    setSending(true);
    try {
      const { data } = await api.post('/chat/conversations/' + conversationId + '/messages/', {
        content: newMessage.trim()
      });
      setMessages(prev => prev.some(msg => msg.id === data.id) ? prev : [...prev, data]);
      setNewMessage('');
      setError('');
      fetchConversations();
    } catch {
      setError('Your message could not be sent. Try again.');
    } finally {
      setSending(false);
    }
  };

  const getOtherUser = (conv) => {
    if (!conv || !user) return { full_name: 'Contact', role: '' };
    return conv.landlord_detail?.id === user.id ? conv.tenant_detail : conv.landlord_detail;
  };

  const filteredConversations = conversations.filter((conv) => {
    const other = getOtherUser(conv);
    const nameMatch = other?.full_name?.toLowerCase().includes(searchQuery.toLowerCase());
    const propMatch = conv.property_title?.toLowerCase().includes(searchQuery.toLowerCase());
    return nameMatch || propMatch;
  });

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem', height: 'calc(100dvh - 128px)', minHeight: '550px' }}>
      
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1 style={{ margin: 0, fontSize: '1.75rem', display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
            <MessageSquare color="var(--primary-indigo)" size={28} /> Messages
          </h1>
          <p style={{ color: 'var(--text-muted)', margin: '0.2rem 0 0 0', fontSize: '0.875rem' }}>
            Conversations about your applications and leases.
          </p>
        </div>
      </div>

      {error && <div role="alert">{error}</div>}
      <div className="chat-layout">
        
        {/* Left Sidebar - Conversations List */}
        <div className="glass-panel" style={{ display: 'flex', flexDirection: 'column', padding: '1rem', gap: '1rem', overflow: 'hidden' }}>
          
          {/* Search Input */}
          <div style={{ position: 'relative' }}>
            <Search size={16} style={{ position: 'absolute', left: '0.75rem', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }} />
            <input
              type="text"
              className="form-input"
              placeholder="Search conversations" aria-label="Search conversations"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{ paddingLeft: '2.25rem', fontSize: '0.85rem', height: '38px' }}
            />
          </div>

          {/* Conversations Items Stream */}
          <div style={{ flex: 1, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            {loading ? (
              <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                Loading conversations...
              </div>
            ) : filteredConversations.length === 0 ? (
              <div style={{ textAlign: 'center', padding: '2rem 1rem', color: 'var(--text-muted)', fontSize: '0.85rem', lineHeight: 1.5, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.5rem' }}>
                <MessageSquare size={24} style={{ opacity: 0.4 }} />
                <span>Start a conversation from an accepted application or an active agreement.</span>
              </div>
            ) : (
              filteredConversations.map((conv) => {
                const other = getOtherUser(conv);
                const isActive = activeConversation?.id === conv.id;
                return (
                  <button
                    key={conv.id}
                    type="button"
                    disabled={sending}
                    aria-pressed={isActive}
                    onClick={() => {
                      if (isActive) return;
                      setMessages([]);
                      setNewMessage('');
                      setSelectedId(conv.id);
                    }}
                    style={{
                      padding: '0.85rem', textAlign: 'left',
                      borderRadius: '0.75rem',
                      cursor: 'pointer',
                      background: isActive ? 'var(--pill-bg)' : 'var(--bg-input)',
                      border: isActive ? '1px solid var(--primary-indigo)' : '1px solid var(--border-color)',
                      transition: 'all 0.2s ease',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.75rem'
                    }}
                  >
                    {/* User Avatar */}
                    <div style={{
                      width: '42px',
                      height: '42px',
                      borderRadius: '50%',
                      background: 'var(--primary-indigo)',
                      color: '#ffffff',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontWeight: 800,
                      fontSize: '1.1rem',
                      flexShrink: 0
                    }}>
                      {other?.full_name?.charAt(0) || 'U'}
                    </div>

                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <strong style={{ fontSize: '0.9rem', color: 'var(--text-main)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {other?.full_name || 'User'}
                        </strong>
                        {conv.last_message && (
                          <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
                            {new Date(conv.last_message.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                          </span>
                        )}
                      </div>

                      <div style={{ fontSize: '0.75rem', color: 'var(--primary-indigo)', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '0.2rem', marginTop: '0.15rem' }}>
                        <Building2 size={12} /> {conv.property_title}
                      </div>

                      {conv.last_message && (
                        <p style={{ fontSize: '0.775rem', color: 'var(--text-muted)', margin: '0.2rem 0 0 0', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {conv.last_message.content}
                        </p>
                      )}
                    </div>

                    {conv.unread_count > 0 && (
                      <span style={{
                        background: '#ef4444',
                        color: '#ffffff',
                        fontSize: '0.7rem',
                        fontWeight: 800,
                        padding: '0.15rem 0.45rem',
                        borderRadius: '1rem'
                      }}>
                        {conv.unread_count}
                      </span>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right Active Chat Window */}
        {activeConversation ? (
          <div className="glass-panel" style={{ display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
            
            {/* Active Chat Header */}
            <div style={{
              padding: '1rem 1.25rem',
              borderBottom: '1px solid var(--border-color)',
              display: 'flex',
              justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem',
              alignItems: 'center',
              background: 'rgba(255, 255, 255, 0.02)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.85rem' }}>
                <div style={{
                  width: '42px',
                  height: '42px',
                  borderRadius: '50%',
                  background: 'var(--primary-indigo)',
                  color: '#ffffff',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontWeight: 800,
                  fontSize: '1.1rem'
                }}>
                  {getOtherUser(activeConversation)?.full_name?.charAt(0) || 'U'}
                </div>
                <div>
                  <h3 style={{ margin: 0, fontSize: '1.05rem', color: 'var(--text-main)', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    {getOtherUser(activeConversation)?.full_name}
                    <span style={{ fontSize: '0.7rem', background: 'var(--pill-bg)', color: 'var(--primary-indigo)', padding: '0.15rem 0.5rem', borderRadius: '1rem', textTransform: 'capitalize', fontWeight: 700 }}>
                      {getOtherUser(activeConversation)?.role}
                    </span>
                  </h3>
                  <span style={{ fontSize: '0.775rem', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '0.25rem', marginTop: '0.15rem' }}>
                    <Building2 size={13} /> {activeConversation.property_title}
                  </span>
                </div>
              </div>

              <div className="chat-actions">
                <a
                  href="/dashboard/agreements"
                  style={{
                    padding: '0.45rem 0.75rem',
                    borderRadius: '0.5rem',
                    background: 'var(--pill-bg)',
                    border: '1px solid var(--pill-border)',
                    color: 'var(--primary-indigo)',
                    fontSize: '0.775rem',
                    fontWeight: 700,
                    textDecoration: 'none',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.35rem'
                  }}
                >
                  <FileText size={14} /> Lease Agreement
                </a>
                <a
                  href="/dashboard/maintenance"
                  style={{
                    padding: '0.45rem 0.75rem',
                    borderRadius: '0.5rem',
                    background: 'var(--bg-input)',
                    border: '1px solid var(--border-color)',
                    color: 'var(--text-main)',
                    fontSize: '0.775rem',
                    fontWeight: 700,
                    textDecoration: 'none',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.35rem'
                  }}
                >
                  <Wrench size={14} /> Request Repair
                </a>
              </div>
            </div>

            {/* Message Stream */}
            <div style={{ flex: 1, padding: '1.25rem', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              
              <div style={{ textAlign: 'center', margin: '0.5rem 0 1rem 0' }}>
                <span style={{ fontSize: '0.725rem', color: 'var(--text-muted)', background: 'var(--bg-input)', padding: '0.3rem 0.75rem', borderRadius: '1rem', border: '1px solid var(--border-color)', display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                  <Lock size={12} /> Only you and this contact can access this thread.
                </span>
              </div>

              {messages.map((msg) => {
                const isMe = msg.sender === user?.id;
                return (
                  <div
                    key={msg.id}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: isMe ? 'flex-end' : 'flex-start'
                    }}
                  >
                    <div style={{
                      maxWidth: '80%', overflowWrap: 'anywhere',
                      padding: '0.75rem 1rem',
                      borderRadius: isMe ? '1rem 1rem 0.15rem 1rem' : '1rem 1rem 1rem 0.15rem',
                      background: isMe ? 'var(--primary-indigo)' : 'var(--bg-input)',
                      color: isMe ? '#ffffff' : 'var(--text-main)',
                      border: isMe ? 'none' : '1px solid var(--border-color)',
                      boxShadow: '0 2px 6px rgba(0,0,0,0.06)',
                      fontSize: '0.9rem',
                      lineHeight: 1.45
                    }}>
                      <div style={{ fontWeight: 700, fontSize: '0.725rem', marginBottom: '0.2rem', color: isMe ? 'rgba(255,255,255,0.85)' : 'var(--primary-indigo)' }}>
                        {isMe ? 'You' : msg.sender_name}
                      </div>
                      <div>{msg.content}</div>
                      <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '0.25rem', marginTop: '0.3rem' }}>
                        <span style={{ fontSize: '0.675rem', color: isMe ? 'rgba(255,255,255,0.75)' : 'var(--text-muted)' }}>
                          {new Date(msg.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                        </span>
                        {isMe && (
                          <CheckCheck size={13} color={msg.is_read ? '#10b981' : 'rgba(255,255,255,0.75)'} />
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
              <div ref={messagesEndRef} />
            </div>

            {/* Message Input Footer */}
            <form onSubmit={handleSendMessage} style={{ padding: '1rem 1.25rem', borderTop: '1px solid var(--border-color)', background: 'var(--bg-card)', display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
              <input
                type="text"
                className="form-input"
                placeholder={`Message ${getOtherUser(activeConversation)?.full_name}...`}
                aria-label="New message"
                disabled={sending}
                value={newMessage}
                onChange={(e) => setNewMessage(e.target.value)}
                style={{ flex: 1, minWidth: 0, padding: '0.75rem 1rem', fontSize: '0.9rem' }}
              />
              <button
                type="submit"
                className="btn-primary"
                disabled={sending || !newMessage.trim()}
                style={{ padding: '0.75rem 1.25rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}
              >
                <Send size={16} /> Send
              </button>
            </form>

          </div>
        ) : (
          <div className="glass-panel" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            <MessageSquare size={48} color="var(--primary-indigo)" style={{ marginBottom: '1rem', opacity: 0.5 }} />
            <h3 style={{ color: 'var(--text-main)', margin: '0 0 0.5rem 0' }}>Select a conversation</h3>
            <p style={{ maxWidth: '360px', margin: 0, fontSize: '0.875rem' }}>
              Choose a conversation to read and send messages.
            </p>
          </div>
        )}

      </div>
    </div>
  );
}
