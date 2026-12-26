'use client';

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';

const API = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/$/, '');
type Profile = { diet: string; city: string; allergens: string[]; budget: number; address: string; lat: number | null; lng: number | null };
type AccountUser = { full_name: string; email: string; email_verified?: boolean };
type Restaurant = { id: string; name: string; city: string; cuisine: string; rating: number; is_open: boolean; price_band: number; eta_minutes: number };
type Dish = { id: string; name: string; price: number; rating: number; spice_level: number; allergens: string[]; veg_type: string; jain_friendly: boolean; eta_minutes: number };
type CartItem = { dish_id: string; name: string; restaurant: string; quantity: number; unit_price: number; line_total: number };
type Cart = { items: CartItem[]; total: number; eta_minutes?: number; empty?: boolean };
type Message = { role: 'assistant' | 'user'; text: string; trace?: string[] };
type Preview = { confirmation_id: string; requires_extra_confirmation: boolean; cart: Cart; expires_in_seconds?: number };
type Order = { order_id: string; status: string; total?: number; eta_minutes?: number; created_at?: string; cart?: Cart; status_history?: { status: string; at: string }[] };
type ChatConfirmation = { confirmation_id: string; requires_extra_confirmation: boolean; second_approval_received?: boolean; cart: Cart };

const cuisines = ['All', 'North Indian', 'South Indian', 'Biryani', 'Chinese', 'Street Food', 'Healthy', 'Desserts', 'Seafood'];
const quickPrompts = ['Find top-rated vegetarian food', 'Show me biryani under ₹300', 'Recommend something spicy', 'What can I order quickly?'];
const money = (n: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(n);

export default function Home() {
  const [token, setToken] = useState('');
  const [accountUser, setAccountUser] = useState<AccountUser | null>(null);
  const [authMode, setAuthMode] = useState<'register' | 'login' | 'forgot' | 'reset'>('login');
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [resetPasswordValue, setResetPasswordValue] = useState('');
  const [actionToken, setActionToken] = useState('');
  const [profile, setProfile] = useState<Profile>({ diet: 'veg', city: 'Bengaluru', allergens: [], budget: 500, address: '', lat: null, lng: null });
  const [profileDraft, setProfileDraft] = useState<Profile>({ diet: 'veg', city: 'Bengaluru', allergens: [], budget: 500, address: '', lat: null, lng: null });
  const [savingProfile, setSavingProfile] = useState(false);
  const [allergenInput, setAllergenInput] = useState('');
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [selectedCuisine, setSelectedCuisine] = useState('All');
  const [search, setSearch] = useState('');
  const [selectedRestaurant, setSelectedRestaurant] = useState<Restaurant | null>(null);
  const [dishes, setDishes] = useState<Dish[]>([]);
  const [menuBusy, setMenuBusy] = useState(false);
  const [messages, setMessages] = useState<Message[]>([{ role: 'assistant', text: 'Hi! I’m Genie. I can discover restaurants, compare dishes and build a cart around your food preferences. What are you craving today?' }]);
  const [input, setInput] = useState('');
  const [cart, setCart] = useState<Cart | null>(null);
  const [busy, setBusy] = useState(false);
  const [cartBusy, setCartBusy] = useState(false);
  const placingOrderRef = useRef(false);
  const [loadingRestaurants, setLoadingRestaurants] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [highValueApproved, setHighValueApproved] = useState(false);
  const [notice, setNotice] = useState('');
  const [activeTab, setActiveTab] = useState<'discover' | 'genie' | 'orders' | 'settings'>('discover');
  const [orders, setOrders] = useState<Order[]>([]);
  const [chatConfirmation, setChatConfirmation] = useState<ChatConfirmation | null>(null);
  const [trackingBusy, setTrackingBusy] = useState(false);

  const request = useCallback(async (path: string, body?: unknown, extraHeaders: Record<string, string> = {}, methodOverride?: string) => {
    const response = await fetch(API + path, {
      method: methodOverride || (body === undefined ? 'GET' : 'POST'),
      headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...extraHeaders },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || data.reply || `Request failed (${response.status})`);
    return data;
  }, [token]);

  const refreshCart = useCallback(async () => {
    if (!token) return;
    try { setCart(await request('/api/cart')); } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not refresh cart'); }
  }, [request, token]);

  const loadRestaurants = useCallback(async () => {
    if (!token) return;
    setLoadingRestaurants(true);
    try {
      const query = new URLSearchParams();
      if (selectedCuisine !== 'All') query.set('cuisine', selectedCuisine);
      const data = await request('/api/restaurants?' + query.toString());
      setRestaurants(data.restaurants || []);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not load restaurants'); }
    finally { setLoadingRestaurants(false); }
  }, [request, selectedCuisine, token]);

  const loadOrders = useCallback(async () => {
    if (!token) return;
    try {
      const data = await request('/api/orders');
      setOrders(data.orders || []);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not load order history'); }
  }, [request, token]);

  useEffect(() => {
    if (!token) return;
    void refreshCart(); void loadRestaurants(); void loadOrders();
    void request('/api/auth/me').then((data: AccountUser) => {
      setAccountUser(data);
      window.localStorage.setItem('twiggy-user', JSON.stringify(data));
    }).catch(() => { /* Keep cached account identity if this optional endpoint is unavailable. */ });
    void request('/api/profile').then((data: Profile) => {
      const next = { ...data, allergens: data.allergens || [], address: data.address || '', lat: data.lat ?? null, lng: data.lng ?? null };
      setProfile(next); setProfileDraft(next);
    }).catch(() => {
      window.localStorage.removeItem('twiggy-token');
      setToken('');
      setNotice('Your saved session expired. Please sign in again.');
    });
  }, [token, refreshCart, loadRestaurants, loadOrders, request]);

  const refreshOrder = useCallback(async (orderId: string) => {
    if (!token) return;
    try {
      const latest = await request(`/api/orders/${encodeURIComponent(orderId)}`);
      setOrders(current => current.map(order => order.order_id === orderId ? { ...order, ...latest } : order));
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not refresh order status'); }
  }, [request, token]);

  useEffect(() => {
    if (!token || activeTab !== 'orders' || orders.length === 0) return;
    const timer = window.setInterval(() => {
      for (const order of orders) if (!['DELIVERED', 'CANCELLED'].includes(order.status)) void refreshOrder(order.order_id);
    }, 12000);
    return () => window.clearInterval(timer);
  }, [activeTab, orders, refreshOrder, token]);

  async function cancelOrder(orderId: string) {
    setTrackingBusy(true);
    try {
      const result = await request('/api/orders/cancel', { order_id: orderId });
      setOrders(current => current.map(order => order.order_id === orderId ? { ...order, ...result } : order));
      setNotice(`Order ${orderId} cancelled`);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not cancel order'); }
    finally { setTrackingBusy(false); }
  }

  function acceptSession(data: any) {
    setToken(data.token);
    window.localStorage.setItem('twiggy-token', data.token);
    if (data.user) {
      setAccountUser(data.user as AccountUser);
      window.localStorage.setItem('twiggy-user', JSON.stringify(data.user));
    }
    if (data.profile) {
      const next: Profile = {
        diet: data.profile.diet || 'veg', city: data.profile.city || 'Bengaluru',
        allergens: data.profile.allergens || [], budget: data.profile.budget || 500,
        address: data.profile.address || '', lat: data.profile.lat ?? null, lng: data.profile.lng ?? null,
      };
      setProfile(next);
      setProfileDraft(next);
    }
    setNotice('');
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const verificationToken = params.get('verify_email');
    const resetToken = params.get('reset_password');
    if (verificationToken) {
      window.history.replaceState({}, '', window.location.pathname);
      void fetch(API + '/api/auth/email/verify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: verificationToken }),
      }).then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Email verification failed');
        acceptSession(data);
      }).catch(error => setNotice(error instanceof Error ? error.message : 'Email verification failed'));
    } else if (resetToken) {
      window.history.replaceState({}, '', window.location.pathname);
      setActionToken(resetToken);
      setAuthMode('reset');
      setNotice('Choose a new password for your account.');
    }
  }, []);

  useEffect(() => {
    const savedToken = window.localStorage.getItem('twiggy-token');
    const savedUser = window.localStorage.getItem('twiggy-user');
    if (savedToken) setToken(savedToken);
    if (savedUser) {
      try { setAccountUser(JSON.parse(savedUser) as AccountUser); }
      catch { window.localStorage.removeItem('twiggy-user'); }
    }
  }, []);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(''), 4000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    const savedTheme = window.localStorage.getItem('twiggy-theme');
    const initialTheme = savedTheme === 'dark' ? 'dark' : 'light';
    setTheme(initialTheme);
    document.documentElement.dataset.theme = initialTheme;
  }, []);

  function toggleTheme() {
    const nextTheme = theme === 'light' ? 'dark' : 'light';
    setTheme(nextTheme);
    document.documentElement.dataset.theme = nextTheme;
    window.localStorage.setItem('twiggy-theme', nextTheme);
  }

  useEffect(() => {
    function onGoogleMessage(event: MessageEvent) {
      if (event.origin !== new URL(API).origin || !event.data?.token || !event.data?.profile) return;
      acceptSession(event.data);
      setNotice('Signed in with Google.');
    }
    window.addEventListener('message', onGoogleMessage);
    return () => window.removeEventListener('message', onGoogleMessage);
  }, []);

  async function saveProfile(event: FormEvent) {
    event.preventDefault();
    setSavingProfile(true);
    setNotice('');
    try {
      const updated = await request('/api/profile', profileDraft, {}, 'PATCH');
      const next: Profile = { ...updated, allergens: updated.allergens || [], address: updated.address || '', lat: updated.lat ?? null, lng: updated.lng ?? null };
      setProfile(next); setProfileDraft(next);
      setNotice('Your preferences have been updated. Genie will use them from now on.');
      await loadRestaurants();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not save preferences'); }
    finally { setSavingProfile(false); }
  }

  function signOut() {
    window.localStorage.removeItem('twiggy-token');
    window.localStorage.removeItem('twiggy-user');
    setAccountUser(null);
    setToken(''); setCart(null); setPreview(null); setOrders([]);
    setAuthMode('login'); setNotice('You have been signed out.');
  }

  async function registerAccount(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const allergens = allergenInput.split(',').map(x => x.trim()).filter(Boolean);
      const data = await request('/api/auth/register', { full_name: fullName, email, password, ...profile, allergens });
      acceptSession(data);
      setNotice(data.message || 'Account created. You are now signed in.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Registration failed'); }
    finally { setBusy(false); }
  }

  async function passwordLogin(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try { acceptSession(await request('/api/auth/login', { email, password })); }
    catch (error) { setNotice(error instanceof Error ? error.message : 'Login failed'); }
    finally { setBusy(false); }
  }

  async function verifyEmail(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try { acceptSession(await request('/api/auth/email/verify', { token: actionToken })); }
    catch (error) { setNotice(error instanceof Error ? error.message : 'Email verification failed'); }
    finally { setBusy(false); }
  }

  async function resendVerification() {
    setBusy(true);
    try {
      const data = await request('/api/auth/email/verification/send', { email });
      setNotice(data.message || 'If the account is eligible, a verification email has been sent.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not resend verification email'); }
    finally { setBusy(false); }
  }

  async function forgotPassword(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const data = await request('/api/auth/password/forgot', { email });
      if (data.dev_token) {
        setActionToken(data.dev_token);
        setAuthMode('reset');
      }
      setNotice(data.message || 'If an account exists, a reset link has been sent.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not request password reset'); }
    finally { setBusy(false); }
  }

  async function resetPassword(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const data = await request('/api/auth/password/reset', { token: actionToken, password: resetPasswordValue });
      setAuthMode('login');
      setPassword('');
      setResetPasswordValue('');
      setActionToken('');
      setNotice(data.message || 'Password updated. Sign in with your new password.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Password reset failed'); }
    finally { setBusy(false); }
  }

  function startGoogleSignIn() {
    const popup = window.open(API + '/api/auth/google/start', 'twiggy-google-auth', 'width=520,height=680');
    if (!popup) setNotice('Allow pop-ups to continue with Google.');
  }

  async function openMenu(restaurant: Restaurant) {
    setSelectedRestaurant(restaurant);
    setMenuBusy(true);
    setDishes([]);
    try {
      const data = await request(`/api/restaurants/${restaurant.id}/menu`);
      setDishes(data.dishes || []);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not load menu'); }
    finally { setMenuBusy(false); }
  }

  async function addDish(dish: Dish) {
    setNotice('');
    try {
      await request('/api/cart/items', { dish_id: dish.id, quantity: 1 });
      await refreshCart();
      setNotice(`${dish.name} added to your cart`);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not add item'); }
  }

  async function streamChatRequest(
    body: { message: string; history: { role: string; content: string }[] },
    idempotencyKey: string,
    onText: (delta: string) => void,
    onTool: (name: string, status: string) => void,
  ) {
    const response = await fetch(API + '/api/chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
        'Idempotency-Key': idempotencyKey,
        Accept: 'text/event-stream',
      },
      body: JSON.stringify(body),
    });

    // Older deployments may not have the streaming route yet. A 404/405 is
    // returned before orchestration starts, so the same idempotency key is safe.
    if (response.status === 404 || response.status === 405) {
      return request('/api/chat', body, { 'Idempotency-Key': idempotencyKey });
    }
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || `Chat stream failed (${response.status})`);
    }
    if (!response.body) throw new Error('Streaming is unavailable in this browser.');

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let result: any = null;
    let completed = false;

    const consumeFrame = (frame: string) => {
      const data = frame.split('\n')
        .filter(line => line.startsWith('data:'))
        .map(line => line.slice(5).trim())
        .join('\n');
      if (!data) return;
      const event = JSON.parse(data);
      if (event.type === 'text' && typeof event.text === 'string') onText(event.text);
      else if (event.type === 'tool') onTool(event.name, event.status);
      else if (event.type === 'done') {
        result = event.result;
        completed = true;
      } else if (event.type === 'error') {
        throw new Error(event.message || 'The chat stream ended unexpectedly. Check your cart before retrying.');
      }
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() || '';
        for (const frame of frames) consumeFrame(frame);
      }
      buffer += decoder.decode();
      if (buffer.trim()) consumeFrame(buffer);
    } finally {
      reader.releaseLock();
    }
    if (!completed || !result) {
      throw new Error('The chat stream disconnected before completion. Check your basket before retrying; the server may still be processing this request.');
    }
    return result;
  }

  async function sendMessage(text = input) {
    const message = text.trim();
    if (!message || !token || busy) return;
    const affirmative = /^(yes|yeah|yep|confirm|place it|go ahead|proceed|i approve)([.! ]*)$/i.test(message);
    const negative = /^(no|nope|cancel|don't place|do not place)([.! ]*)$/i.test(message);
    const pending = chatConfirmation;
    setInput('');
    setMessages(current => [...current, { role: 'user', text: message }]);
    setBusy(true);
    setActiveTab('genie');

    if (pending && (affirmative || negative)) {
      try {
        if (negative) {
          setChatConfirmation(null);
          setMessages(current => [...current, { role: 'assistant', text: 'No order was placed. I cancelled this checkout preview; your basket is unchanged.' }]);
          return;
        }
        if (pending.requires_extra_confirmation && !pending.second_approval_received) {
          setChatConfirmation({ ...pending, second_approval_received: true });
          setMessages(current => [...current, { role: 'assistant', text: `This order is above ₹2,000. I need one more explicit approval for the ${money(pending.cart.total)} total. Reply “yes” again only if you approve this amount.` }]);
          return;
        }
        const placed = await request('/api/orders/place', {
          confirmation_id: pending.confirmation_id,
          high_value_approval: pending.requires_extra_confirmation && !!pending.second_approval_received,
        });
        const order: Order = { order_id: placed.order_id, status: placed.status || 'PLACED', total: placed.total, eta_minutes: placed.eta_minutes };
        setOrders(current => [order, ...current.filter(x => x.order_id !== order.order_id)]);
        setChatConfirmation(null);
        setMessages(current => [...current, { role: 'assistant', text: `Your order ${order.order_id} is confirmed and currently ${order.status}. Open Orders to follow delivery progress.` }]);
        await refreshCart();
        await loadOrders();
        setActiveTab('orders');
      } catch (error) {
        setChatConfirmation(null);
        setMessages(current => [...current, { role: 'assistant', text: error instanceof Error ? error.message : 'The order could not be placed. Please review your basket and preview again.' }]);
      } finally { setBusy(false); }
      return;
    }

    if (pending) setChatConfirmation(null);
    try {
      const idempotencyKey = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `tg-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const chatBody = { message, history: messages.slice(-10).map(m => ({ role: m.role, content: m.text })) };
      setMessages(current => [...current, { role: 'assistant', text: '', trace: [] }]);
      let streamedText = '';
      const data = await streamChatRequest(
        chatBody,
        idempotencyKey,
        delta => {
          streamedText += delta;
          setMessages(current => current.map((item, index) =>
            index === current.length - 1 && item.role === 'assistant'
              ? { ...item, text: item.text + delta }
              : item
          ));
        },
        (name, status) => {
          setMessages(current => current.map((item, index) => {
            if (index !== current.length - 1 || item.role !== 'assistant') return item;
            const trace = [...(item.trace || [])];
            if (status === 'running') trace.push(`running:${name}`);
            else {
              const pendingIndex = trace.lastIndexOf(`running:${name}`);
              if (pendingIndex >= 0) trace[pendingIndex] = `complete:${name}`;
              else trace.push(`complete:${name}`);
            }
            return { ...item, trace };
          }));
        },
      );
      const replyText = typeof data.reply === 'string' ? data.reply : JSON.stringify(data.reply, null, 2);
      const diagnosticText = typeof data.diagnostic === 'string' && data.diagnostic.trim()
        ? `\\n\\nProvider diagnostic: ${data.error_type || 'Error'} — ${data.diagnostic}`
        : '';
      setMessages(current => current.map((item, index) =>
        index === current.length - 1 && item.role === 'assistant'
          ? { ...item, text: streamedText || replyText, trace: data.tool_trace || item.trace || [] }
          : item
      ));
      if (data.pending_confirmation?.confirmation_id) setChatConfirmation(data.pending_confirmation);
      if (diagnosticText) setMessages(current => current.map((item, index) =>
        index === current.length - 1 && item.role === 'assistant'
          ? { ...item, text: item.text + diagnosticText }
          : item
      ));
      await refreshCart();
    } catch (error) {
      const messageText = error instanceof Error ? error.message : 'Genie could not complete that request. Please try again.';
      setMessages(current => current.map((item, index) =>
        index === current.length - 1 && item.role === 'assistant'
          ? { ...item, text: item.text ? item.text + '\\n\\n' + messageText : messageText }
          : item
      ));
    } finally { setBusy(false); }
  }

  async function changeCartQuantity(item: CartItem, quantity: number) {
    if (cartBusy || quantity < 0 || quantity > 50) return;
    setCartBusy(true);
    setNotice('');
    try {
      const updated = await request('/api/cart/items/update', { dish_id: item.dish_id, quantity });
      setCart(updated);
      setPreview(null);
      setHighValueApproved(false);
      setNotice(quantity === 0 ? `${item.name} removed from your basket` : `${item.name} quantity updated`);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not update basket'); }
    finally { setCartBusy(false); }
  }

  async function makePreview() {
    if (cartBusy || busy) return;
    setNotice('');
    try {
      const data = await request('/api/orders/preview', {});
      setPreview(data);
      setHighValueApproved(false);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not prepare order preview'); }
  }

  async function placeOrder() {
    if (placingOrderRef.current || busy || !preview?.confirmation_id) return;
    placingOrderRef.current = true;
    if (preview.requires_extra_confirmation && !highValueApproved) { placingOrderRef.current = false; setHighValueApproved(true); return; }
    setBusy(true);
    try {
      const data = await request('/api/orders/place', { confirmation_id: preview.confirmation_id, high_value_approval: highValueApproved });
      const placedOrder: Order = { order_id: data.order_id, status: data.status || 'PLACED', total: data.total, eta_minutes: data.eta_minutes };
      setOrders(current => [placedOrder, ...current.filter(order => order.order_id !== placedOrder.order_id)]);
      setMessages(current => [...current, { role: 'assistant', text: `Order ${data.order_id} is ${placedOrder.status}. You can follow its progress in Orders.` }]);
      setPreview(null); setHighValueApproved(false); await refreshCart();
      setActiveTab('orders');
      setNotice(`Order ${data.order_id} confirmed`);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Order could not be placed'); }
    finally { placingOrderRef.current = false; setBusy(false); }
  }

  const visibleRestaurants = useMemo(() => restaurants.filter(r => r.name.toLowerCase().includes(search.toLowerCase()) || r.cuisine.toLowerCase().includes(search.toLowerCase())), [restaurants, search]);
  const itemCount = cart?.items?.reduce((sum, item) => sum + item.quantity, 0) || 0;

  if (!token) return (
    <main className="auth-page">
      <div className="auth-glow auth-glow-one" /><div className="auth-glow auth-glow-two" />
      <nav className="topbar"><a className="wordmark" href="#"><span className="brand-symbol">✳</span> twiggy<span>genie</span></a><span className="top-note">A little smarter. A lot more delicious.</span><button type="button" className="theme-toggle" onClick={toggleTheme} aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`} title={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`}><span aria-hidden="true">{theme === 'light' ? '☾' : '☀'}</span><span>{theme === 'light' ? 'Dark mode' : 'Light mode'}</span></button></nav>
      <section className="welcome-layout">
        <div className="welcome-copy"><span className="eyebrow"><i /> YOUR AI FOOD COMPANION</span><h1>Good food.<br /><em>Good mood.</em><br />Genie knows.</h1><p>Discover local favourites, get thoughtful recommendations and order with your preferences in control.</p><div className="welcome-points"><span>✦ Preference-aware picks</span><span>✦ Allergen-conscious menus</span><span>✦ You stay in control</span></div><div className="food-orbit"><div className="orbit-ring" /><div className="orbit-plate">🥘</div><span className="orbit-tag tag-one">Fresh picks</span><span className="orbit-tag tag-two">Made for you</span><span className="orbit-star">✦</span></div></div>
        <form className="profile-card" onSubmit={authMode==='register'?registerAccount:authMode==='login'?passwordLogin:authMode==='forgot'?forgotPassword:authMode==='reset'?resetPassword:passwordLogin}>
          <div className="card-kicker">YOUR ACCOUNT <span>SECURE SIGN-IN</span></div>
          <h2>{authMode==='register'?'Set your table.':authMode==='login'?'Welcome back.':authMode==='forgot'?'Reset your password.':authMode==='reset'?'Choose a new password.':'Welcome back.'}</h2>
          <p>{authMode==='register'?'Create an account and save your food preferences.':authMode==='login'?'Sign in with your email and password.':authMode==='forgot'?'We’ll send a secure password-reset link to your email.':authMode==='reset'?'Your reset link is valid for 30 minutes.':'Sign in with your email and password.'}</p>
          {authMode==='register' ? <>
            <label htmlFor="fullName">Full name</label><input id="fullName" value={fullName} onChange={e=>setFullName(e.target.value)} required maxLength={100} />
            <label htmlFor="email">Gmail / email address</label><input id="email" type="email" autoComplete="email" value={email} onChange={e=>setEmail(e.target.value)} required />
            <label htmlFor="password">Password <small>minimum 10 characters</small></label><div className="password-field"><input id="password" type={showPassword?'text':'password'} autoComplete="new-password" value={password} onChange={e=>setPassword(e.target.value)} minLength={10} required /><button type="button" className="password-visibility" onClick={()=>setShowPassword(v=>!v)} aria-label={showPassword?'Hide password':'Show password'} title={showPassword?'Hide password':'Show password'}>{showPassword?'Hide':'Show'}</button></div>
            <label>How do you eat?</label><div className="diet-options">{[{value:'veg',label:'Veg',icon:'🥬'},{value:'jain',label:'Jain',icon:'🌿'},{value:'eggetarian',label:'Egg',icon:'🥚'},{value:'nonveg',label:'Non-veg',icon:'🍗'}].map(x=><button type="button" key={x.value} className={profile.diet===x.value?'selected':''} onClick={()=>setProfile(p=>({...p,diet:x.value}))}><span>{x.icon}</span>{x.label}</button>)}</div>
            <div className="form-grid"><div><label htmlFor="city">Your city</label><select id="city" value={profile.city} onChange={e=>setProfile(p=>({...p,city:e.target.value}))}>{['Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune'].map(x=><option key={x}>{x}</option>)}</select></div><div><label htmlFor="budget">Budget per order</label><div className="input-prefix"><span>₹</span><input id="budget" type="number" min="1" max="100000" value={profile.budget} onChange={e=>setProfile(p=>({...p,budget:Number(e.target.value)}))} required /></div></div></div>
            <label htmlFor="address">Delivery address <small>optional</small></label><input id="address" value={profile.address} onChange={e=>setProfile(p=>({...p,address:e.target.value}))} maxLength={500} placeholder="House / street / area" />
            <label htmlFor="allergens">Avoid ingredients <small>optional · comma separated</small></label><input id="allergens" value={allergenInput} onChange={e=>setAllergenInput(e.target.value)} placeholder="e.g. peanuts, dairy" />
          </> : authMode==='login' || authMode==='forgot' ? <>
            <label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="email" value={email} onChange={e=>setEmail(e.target.value)} required />
            {authMode==='login'&&<><label htmlFor="password">Password</label><div className="password-field"><input id="password" type={showPassword?'text':'password'} autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} required /><button type="button" className="password-visibility" onClick={()=>setShowPassword(v=>!v)} aria-label={showPassword?'Hide password':'Show password'} title={showPassword?'Hide password':'Show password'}>{showPassword?'Hide':'Show'}</button></div></>}
          </> : authMode==='reset' ? <>
            <label htmlFor="newPassword">New password <small>minimum 10 characters</small></label><div className="password-field"><input id="newPassword" type={showPassword?'text':'password'} value={resetPasswordValue} onChange={e=>setResetPasswordValue(e.target.value)} minLength={10} required /><button type="button" className="password-visibility" onClick={()=>setShowPassword(v=>!v)} aria-label={showPassword?'Hide password':'Show password'} title={showPassword?'Hide password':'Show password'}>{showPassword?'Hide':'Show'}</button></div>
          </> : null}
          <button className="primary-btn profile-submit" type="submit" disabled={busy}>{busy?'Please wait…':authMode==='register'?'Create account':authMode==='login'?'Sign in':authMode==='forgot'?'Send reset link':authMode==='reset'?'Update password':'Sign in'} <span>↗</span></button>
          {authMode==='login'&&<button type="button" className="primary-btn google-btn profile-submit" onClick={startGoogleSignIn}>Continue with Google <span>↗</span></button>}
          <div className="privacy-note">{notice || 'Your account and food preferences stay linked to your profile.'}</div>
          <div className="privacy-note">
            {authMode!=='register'&&<button type="button" onClick={()=>{setAuthMode('register');setNotice('');}}>Create account</button>}
            {authMode!=='login'&&<button type="button" onClick={()=>{setAuthMode('login');setNotice('');}}>Email login</button>}
            {authMode==='login'&&<button type="button" onClick={()=>{setAuthMode('forgot');setNotice('');}}>Forgot password?</button>}
          </div>
        </form>
      </section><footer className="landing-footer"><span>TWIGGY GENIE © 2026</span><span>Thoughtful ordering, powered by AI.</span></footer>
      {notice && <div className="toast">{notice}</div>}
    </main>
  );

  return (
    <main className="app-page">
      <header className="app-topbar"><a className="wordmark" href="#"><span className="brand-symbol">✳</span> twiggy<span>genie</span></a><div className="delivery-location"><span className="location-pin">⌖</span><div><small>DELIVERING IN</small><b>{profile.city}</b></div></div><div className="top-actions"><button type="button" className="theme-toggle app-theme-toggle" onClick={toggleTheme} aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`} title={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`}><span aria-hidden="true">{theme === 'light' ? '☾' : '☀'}</span><span>{theme === 'light' ? 'Dark' : 'Light'}</span></button><span className="secure-pill"><i /> Profile protected</span><button className="avatar-button" onClick={()=>{setProfileDraft(profile);setActiveTab('settings');}} aria-label="Open profile" title="Open profile">{accountUser?.full_name?.trim()?.charAt(0)?.toUpperCase() || 'S'}</button></div></header>
      <div className="app-shell">
        <aside className="left-rail"><div className="rail-label">YOUR SPACE</div><button className={activeTab==='discover'?'rail-link active':'rail-link'} onClick={()=>setActiveTab('discover')}><span>⌂</span> Discover</button><button className={activeTab==='genie'?'rail-link active':'rail-link'} onClick={()=>setActiveTab('genie')}><span>✳</span> Ask Genie</button><button className={activeTab==='orders'?'rail-link active':'rail-link'} onClick={()=>{setActiveTab('orders');for(const order of orders)void refreshOrder(order.order_id);}}><span>▤</span> Orders <small className="orders-count">{orders.length}</small></button><button className={activeTab==='settings'?'rail-link active':'rail-link'} onClick={()=>{setProfileDraft(profile);setActiveTab('settings');}}><span>⚙</span> Profile & preferences</button><div className="rail-divider" /><div className="rail-label">YOUR PREFERENCES</div><div className="preference-card"><span className="preference-icon">♧</span><div><b>{profile.diet}</b><small>Diet preference</small></div><span className="preference-check">✓</span></div><div className="preference-card"><span className="preference-icon">₹</span><div><b>{money(profile.budget)}</b><small>Order budget</small></div></div><div className="preference-card"><span className="preference-icon">⌖</span><div><b>{profile.city}</b><small>Delivery city</small></div></div><div className="rail-tip"><span>✦ GENIE TIP</span><p>Tell Genie your mood, budget or craving. It’ll find a match.</p><button onClick={()=>sendMessage('Recommend a highly rated meal within my budget.')}>Find my next meal ↗</button></div></aside>

        <section className="main-content">
          <div className="mobile-tabs"><button className={activeTab==='discover'?'active':''} onClick={()=>setActiveTab('discover')}>Discover</button><button className={activeTab==='genie'?'active':''} onClick={()=>setActiveTab('genie')}>Ask Genie</button><button className={activeTab==='orders'?'active':''} onClick={()=>{setActiveTab('orders');for(const order of orders)void refreshOrder(order.order_id);}}>Orders ({orders.length})</button><button className={activeTab==='settings'?'active':''} onClick={()=>{setProfileDraft(profile);setActiveTab('settings');}}>Preferences</button></div>
          {activeTab==='discover' ? <>
            <div className="greeting-row"><div><span className="eyebrow"><i /> YOUR PERSONAL FOOD DESK</span><h1>What sounds <em>good</em> today?</h1><p>Handpicked possibilities, filtered around your preferences.</p></div><div className="date-chip">✧ CURATED FOR YOU</div></div>
            <div className="feature-banner"><div className="banner-copy"><span>THE GENIE EDIT · TODAY’S MOOD</span><h2>A little comfort.<br /><em>A lot of flavour.</em></h2><p>Let your cravings lead. We’ll handle the thoughtful filtering.</p><button onClick={()=>sendMessage('Find me a comforting, highly rated meal within my budget.')}>Ask Genie to explore <span>↗</span></button></div><div className="banner-food"><div className="banner-food-plate">🍛</div><span className="floating-note note-top">✦ Smart picks</span><span className="floating-note note-bottom">♥ Made for your mood</span></div></div>
            <div className="section-heading"><div><span className="eyebrow">EXPLORE THE NEIGHBOURHOOD</span><h2>Find your kind of food</h2></div><div className="search-box"><span>⌕</span><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search restaurants or cuisine" /></div></div>
            <div className="cuisine-strip">{cuisines.map(c=><button key={c} className={selectedCuisine===c?'chosen':''} onClick={()=>setSelectedCuisine(c)}>{c==='All'?'✦':c==='Biryani'?'🍚':c==='South Indian'?'🥞':c==='North Indian'?'🍲':c==='Chinese'?'🥢':c==='Street Food'?'🌮':c==='Healthy'?'🥗':c==='Desserts'?'🍰':'🍤'} <span>{c}</span></button>)}</div>
            <div className="section-heading restaurant-heading"><div><span className="eyebrow">GOOD PLACES, GOOD PLATES</span><h2>Restaurants around you <span className="result-count">{visibleRestaurants.length}</span></h2></div><span className="sort-note">Open places appear first · Top rated</span></div>
            {loadingRestaurants ? <div className="loading-state">Finding your local favourites…</div> : visibleRestaurants.length===0 ? <div className="empty-state">No restaurants match this search. Try another cuisine or search.</div> : <div className="restaurant-grid">{visibleRestaurants.slice(0,12).map((r,i)=><article className="restaurant-card" key={r.id}><button className="restaurant-visual" onClick={()=>openMenu(r)} aria-label={`View ${r.name} menu`}><div className={`food-art art-${i%6}`}><span>{['🍛','🥘','🍜','🥗','🥞','🍲'][i%6]}</span></div><span className={r.is_open?'open-badge':'closed-badge'}>{r.is_open?'● OPEN':'CLOSED'}</span><span className="rating-badge">★ {r.rating.toFixed(1)}</span></button><div className="restaurant-info"><div><h3>{r.name}</h3><p>{r.cuisine} · {r.city}</p></div><span className="price-band">{'₹'.repeat(Math.max(1,Math.min(3,r.price_band)))}</span></div><div className="restaurant-meta"><span>◷ {r.eta_minutes} min</span><span>Preference checked ✓</span></div><button className="view-menu" disabled={!r.is_open} onClick={()=>openMenu(r)}>{r.is_open?'Explore menu':'Currently unavailable'} <span>→</span></button></article>)}</div>}
            {visibleRestaurants.length>12&&<p className="more-note">Showing 12 of {visibleRestaurants.length} matches. Refine your search to discover more.</p>}
          </> : activeTab==='genie' ? <section className="genie-workspace"><div className="genie-heading"><span className="eyebrow"><i /> YOUR AI FOOD CONCIERGE</span><h1>Talk cravings.<br /><em>Meet your match.</em></h1><p>Genie searches your city, checks your food preferences and helps you build your cart.</p></div><div className="chat-card"><div className="chat-card-head"><div className="genie-avatar">✳</div><div><b>Genie Assistant</b><small><i /> Connected to Twiggy commerce</small></div><span className="powered-by">GEMINI · LIVE</span></div><div className="chat-messages">{messages.map((m,i)=><div className={`chat-message ${m.role}`} key={i}><div className="chat-face">{m.role==='assistant'?'✳':'S'}</div><div className="chat-message-body"><div className="chat-bubble">{m.text}</div>{m.trace?.length? <div className="trace-list"><span>TOOL ACTIVITY</span>{m.trace.map((t,j)=><b key={t+j}>{t.startsWith('running:')?'◷':'✓'} {t.replace(/^(running:|complete:)/,'').replaceAll('_',' ')}</b>)}</div>:null}</div></div>)}{busy&&<div className="thinking"><span /><span /><span /> Genie is thinking through the options…</div>}</div><div className="suggested-prompts">{quickPrompts.map(p=><button key={p} onClick={()=>sendMessage(p)} disabled={busy}>{p}</button>)}</div><form className="chat-compose" onSubmit={e=>{e.preventDefault();void sendMessage();}}><input value={input} onChange={e=>setInput(e.target.value)} placeholder="Tell Genie what you're craving…" disabled={busy}/><button disabled={busy||!input.trim()} aria-label="Send message">↗</button></form><div className="chat-footnote">Genie can suggest and prepare your order. You approve every checkout.</div></div></section> : activeTab==='orders' ? <section className="orders-workspace"><div className="genie-heading"><span className="eyebrow"><i /> YOUR ORDERS</span><h1>Every order,<br /><em>in the loop.</em></h1><p>Track live progress, review your order and cancel while it is still eligible.</p></div>{orders.length===0?<div className="orders-empty"><div>▤</div><b>No orders in this session yet</b><p>Once you place an order, it will appear here with its live status. Orders placed before this tracking view was added are not automatically imported.</p><button onClick={()=>setActiveTab('discover')}>Discover restaurants ↗</button></div>:<div className="orders-list">{orders.map(order=>{const stages=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'];const current=stages.indexOf(order.status);return <article className="tracked-order" key={order.order_id}><div className="tracked-order-head"><div><span className="eyebrow">ORDER CONFIRMED</span><h2>{order.order_id}</h2><small>{order.created_at?new Date(order.created_at).toLocaleString():'Just placed'}</small></div><span className={`status-pill ${order.status==='DELIVERED'?'complete':order.status==='CANCELLED'?'cancelled':''}`}>{order.status.replaceAll('_',' ')}</span></div><div className="order-progress">{stages.map((stage,index)=><div className={`order-stage ${current>=index?'reached':''}`} key={stage}><span>{current>index?'✓':index+1}</span><small>{stage.replaceAll('_',' ')}</small></div>)}</div>{order.status==='CANCELLED'?<p className="order-status-note">This order has been cancelled.</p>:order.status==='DELIVERED'?<p className="order-status-note">Your order has been delivered. Enjoy!</p>:<p className="order-status-note">{order.status==='PLACED'?'Waiting for restaurant acceptance.':order.status==='ACCEPTED'?'The restaurant has accepted your order.':order.status==='PREPARING'?'Your food is being prepared.':'Your order is on its way.'}</p>}<div className="tracked-order-meta"><span>Total <b>{money(order.total ?? order.cart?.total ?? 0)}</b></span><span>ETA <b>{order.eta_minutes ?? order.cart?.eta_minutes ?? '—'} min</b></span><button disabled={trackingBusy} onClick={()=>void refreshOrder(order.order_id)}>↻ Refresh status</button></div>{['PLACED','ACCEPTED'].includes(order.status)&&<button className="cancel-order-btn" disabled={trackingBusy} onClick={()=>void cancelOrder(order.order_id)}>Cancel order</button>}</article>})}</div>}</section> : <section className="settings-workspace">
            <div className="genie-heading"><span className="eyebrow"><i /> YOUR ACCOUNT SETTINGS</span><h1>Your food,<br /><em>your preferences.</em></h1><p>Update these any time. Genie and checkout will use your latest saved choices.</p></div>
            <form className="settings-card" onSubmit={saveProfile}>
              <div className="settings-section-title"><div><span className="eyebrow">ACCOUNT DETAILS</span><h2>{accountUser?.full_name || 'Your account'}</h2><p>{accountUser?.email || 'Signed-in account'}</p></div><span className="settings-symbol">◎</span></div>
              <div className="settings-actions"><button type="button" className="text-btn" onClick={signOut}>Sign out</button></div>
              <div className="settings-divider" />
              <div className="settings-section-title"><div><span className="eyebrow">FOOD & SAFETY</span><h2>How you like to eat</h2></div><span className="settings-symbol">🥗</span></div>
              <label htmlFor="pref-diet">Diet preference</label><select id="pref-diet" value={profileDraft.diet} onChange={e=>setProfileDraft(p=>({...p,diet:e.target.value}))}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select>
              <label htmlFor="pref-allergens">Allergies / ingredients to avoid <small>comma separated</small></label><input id="pref-allergens" value={profileDraft.allergens.join(', ')} onChange={e=>setProfileDraft(p=>({...p,allergens:e.target.value.split(',').map(x=>x.trim()).filter(Boolean)}))} placeholder="e.g. peanuts, dairy, gluten" />
              <div className="settings-divider" />
              <div className="settings-section-title"><div><span className="eyebrow">BUDGET & DELIVERY</span><h2>Where to deliver</h2></div><span className="settings-symbol">⌖</span></div>
              <div className="settings-grid"><div><label htmlFor="pref-city">City</label><input id="pref-city" value={profileDraft.city} onChange={e=>setProfileDraft(p=>({...p,city:e.target.value}))} required maxLength={100} /></div><div><label htmlFor="pref-budget">Maximum order budget</label><div className="input-prefix"><span>₹</span><input id="pref-budget" type="number" min="1" max="100000" value={profileDraft.budget} onChange={e=>setProfileDraft(p=>({...p,budget:Number(e.target.value)}))} required /></div></div></div>
              <label htmlFor="pref-address">Delivery address</label><input id="pref-address" value={profileDraft.address} onChange={e=>setProfileDraft(p=>({...p,address:e.target.value}))} maxLength={500} placeholder="House number, street, area" />
              <p className="settings-help">Enter your complete delivery address, including house or flat number, street, area and landmark. Coordinates are handled internally and are not required from you.</p>
              <div className="settings-actions"><button className="primary-btn" type="submit" disabled={savingProfile}>{savingProfile?'Saving…':'Save preferences'} <span>↗</span></button><button type="button" className="text-btn" onClick={()=>setProfileDraft(profile)} disabled={savingProfile}>Discard changes</button></div>
            </form>
          </section>}
        </section>

        <aside className="right-rail"><div className="cart-panel"><div className="cart-title"><div><span className="eyebrow">READY WHEN YOU ARE</span><h2>Your basket <span>{itemCount}</span></h2></div><div className="basket-icon">⌑</div></div>{!cart||cart.empty?<div className="cart-empty"><div>🛍️</div><b>Your basket is open</b><p>Add a dish from a menu or ask Genie to find something delicious.</p><button onClick={()=>setActiveTab('genie')}>Ask Genie ↗</button></div>:<><div className="basket-items">{cart.items.map(item=><div className="basket-item" key={item.dish_id}><div className="basket-thumb">🍽</div><div className="basket-item-copy"><b>{item.name}</b><small>{item.restaurant}</small><span>{money(item.unit_price)} each</span><div className="basket-quantity"><button type="button" aria-label={`Decrease ${item.name} quantity`} title="Decrease quantity" disabled={cartBusy} onClick={()=>void changeCartQuantity(item, item.quantity - 1)}>−</button><span>{item.quantity}</span><button type="button" aria-label={`Increase ${item.name} quantity`} title="Increase quantity" disabled={cartBusy || item.quantity >= 50} onClick={()=>void changeCartQuantity(item, item.quantity + 1)}>+</button><button type="button" className="basket-remove" disabled={cartBusy} onClick={()=>void changeCartQuantity(item, 0)}>Remove</button></div></div><strong>{money(item.line_total)}</strong></div>)}</div><div className="basket-summary"><div><span>Item total</span><b>{money(cart.total)}</b></div><div><span>Delivery estimate</span><b>{cart.eta_minutes ?? '—'} min</b></div><div className="basket-total"><span>To pay</span><b>{money(cart.total)}</b></div><button className="checkout-btn" disabled={cartBusy || busy} onClick={makePreview}>{cartBusy ? 'Updating basket…' : 'Review your order'} <span>↗</span></button></div></>}
            {preview&&<div className="checkout-preview"><div className="preview-top"><b>Review before checkout</b><button onClick={()=>{setPreview(null);setHighValueApproved(false);}}>×</button></div><p>Order total <strong>{money(preview.cart?.total || cart?.total || 0)}</strong></p><small>Confirmation is time-limited. Please review the basket before placing your order.</small>{preview.requires_extra_confirmation&&<div className="approval-warning">This order is above ₹2,000 and needs a second explicit approval.</div>}{preview.requires_extra_confirmation&&!highValueApproved?<button className="checkout-btn" disabled={busy} onClick={()=>setHighValueApproved(true)}>I approve this amount</button>:<button className="checkout-btn" disabled={busy} onClick={placeOrder}>{busy?'Processing…':'Confirm and place order'}</button>}<button className="text-btn" onClick={()=>{setPreview(null);setHighValueApproved(false);}}>Cancel checkout</button></div>}
            <div className="safety-note"><span>✦</span><p><b>Your choices stay yours.</b><br />Dietary filters and allergen checks are applied by the commerce backend.</p></div></div><div className="agent-status"><span className="pulse-dot" /> GENIE SYSTEMS <b>ONLINE</b><small>Gemini assistant · Secure commerce API</small></div></aside>
      </div>
      {selectedRestaurant&&<div className="modal-backdrop" role="presentation" onClick={()=>setSelectedRestaurant(null)}><section className="menu-modal" role="dialog" aria-modal="true" aria-label={`${selectedRestaurant.name} menu`} onClick={e=>e.stopPropagation()}><div className="menu-modal-head"><div><span className="eyebrow">RESTAURANT MENU</span><h2>{selectedRestaurant.name}</h2><p>{selectedRestaurant.cuisine} · ★ {selectedRestaurant.rating.toFixed(1)} · {selectedRestaurant.eta_minutes} min</p></div><button onClick={()=>setSelectedRestaurant(null)} aria-label="Close menu">×</button></div>{menuBusy?<div className="loading-state">Loading preference-safe menu…</div>:<div className="dish-list">{dishes.map(d=><article className="dish-row" key={d.id}><div className="dish-emoji">{d.veg_type==='veg'?'🥗':'🍗'}</div><div className="dish-copy"><div className="dish-name">{d.name} <span className={d.veg_type==='veg'?'veg-dot':'nonveg-dot'} /></div><div className="dish-details">★ {d.rating.toFixed(1)} · {d.eta_minutes} min · Spice {d.spice_level}/5</div>{d.allergens?.length?<div className="allergen-tags">Contains: {d.allergens.join(', ')}</div>:<div className="allergen-tags safe">No listed allergens</div>}</div><div className="dish-action"><b>{money(d.price)}</b><button disabled={!selectedRestaurant.is_open} onClick={()=>addDish(d)}>ADD +</button></div></article>)}</div>}</section></div>}
      {notice&&<div className="toast" role="status">{notice}<button onClick={()=>setNotice('')}>×</button></div>}
      <footer className="app-footer"><span>TWIGGY GENIE © 2026</span><span>Food discovery, with a little more thought.</span><span>Powered by Gemini + MCP</span></footer>
    </main>
  );
}
