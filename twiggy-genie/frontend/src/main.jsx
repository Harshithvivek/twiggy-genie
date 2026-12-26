import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

const API = import.meta.env.VITE_API_URL || "";

function App() {
  const [token, setToken] = useState(localStorage.getItem("twiggy_token") || "");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState([]);
  const [cart, setCart] = useState({ items: [], subtotal: "0.00", total: "0.00" });
  const [preview, setPreview] = useState(null);
  const [activity, setActivity] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loginLoading, setLoginLoading] = useState(false);
  const [error, setError] = useState("");
  const streamRef = useRef(null);

  const headers = () => ({ "Content-Type": "application/json", Authorization: `Bearer ${token}` });

  async function login(event) {
    event.preventDefault();
    setError("");
    setLoginLoading(true);
    try {
      const response = await fetch(`${API}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const data = await response.json();
      if (!response.ok) {
        setError(data.detail || "Login failed. Check your email and password.");
        return;
      }
      localStorage.setItem("twiggy_token", data.access_token);
      setToken(data.access_token);
    } catch {
      setError("Could not reach the backend. Make sure it is running at http://127.0.0.1:8000 and restart the frontend.");
    } finally {
      setLoginLoading(false);
    }
  }

  async function refreshCart() {
    if (!token) return;
    const response = await fetch(`${API}/api/cart`, { headers: headers() });
    if (response.ok) setCart(await response.json());
  }

  useEffect(() => {
    refreshCart();
  }, [token]);

  async function sendMessage(event) {
    event.preventDefault();
    if (!token || !message.trim() || loading) return;
    setLoading(true);
    setError("");
    setActivity([]);
    setMessages((old) => [...old, { role: "user", content: message }]);
    const sent = message;
    setMessage("");
    try {
      const response = await fetch(`${API}/api/genie/chat`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ message: sent }),
      });
      if (!response.ok) throw new Error(`Agent request failed (${response.status})`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finalText = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";
        for (const part of parts) {
          if (!part.startsWith("data: ")) continue;
          const data = JSON.parse(part.slice(6));
          if (data.type === "tool_call" || data.type === "tool_result" || data.type === "status") {
            setActivity((old) => [...old, data]);
          }
          if (data.type === "error") setError(data.content);
          if (data.type === "final") finalText += data.content;
        }
      }
      if (finalText) setMessages((old) => [...old, { role: "assistant", content: finalText }]);
      await refreshCart();
    } catch (caught) {
      setError(caught.message);
    } finally {
      setLoading(false);
    }
  }

  async function previewOrder() {
    setError("");
    const response = await fetch(`${API}/api/orders/preview`, {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({}),
    });
    const data = await response.json();
    if (!response.ok) setError(data.detail || "Preview failed");
    else setPreview(data);
  }

  async function confirmOrder() {
    if (!preview) return;
    const response = await fetch(`${API}/api/orders`, {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({ confirmation_id: preview.confirmation_id, confirm: true }),
    });
    const data = await response.json();
    if (!response.ok) setError(data.detail || "Order failed");
    else {
      setMessages((old) => [...old, { role: "assistant", content: `Order ${data.id} placed with status ${data.status}.` }]);
      setPreview(null);
      await refreshCart();
    }
  }

  if (!token) {
    return (
      <main className="login-shell">
        <form className="login-card" onSubmit={login}>
          <h1>Twiggy Genie</h1>
          <p>Sign in to start ordering.</p>
          <label>Email<input value={email} onChange={(event) => setEmail(event.target.value)} type="email" required /></label>
          <label>Password<input value={password} onChange={(event) => setPassword(event.target.value)} type="password" required /></label>
          {error && <div className="error">{error}</div>}
          <button type="submit" disabled={loginLoading}>{loginLoading ? "Signing in…" : "Sign in"}</button>
        </form>
      </main>
    );
  }

  return (
    <main className="shell">
      <section className="chat">
        <header>
          <div><span className="brand">T</span><strong>Twiggy Genie</strong></div>
          <button className="logout" onClick={() => { localStorage.removeItem("twiggy_token"); setToken(""); }}>Sign out</button>
        </header>
        <div className="messages" ref={streamRef}>
          {messages.map((item, index) => (
            <div className={`bubble ${item.role}`} key={index}>{item.content}</div>
          ))}
          {activity.length > 0 && (
            <div className="activity">
              {activity.map((item, index) => (
                <div key={index}><span>{item.type === "tool_call" ? "Tool" : item.type === "status" ? "Status" : "Result"}</span> {item.name || item.content}</div>
              ))}
            </div>
          )}
          {loading && <div className="bubble assistant">Genie is working…</div>}
        </div>
        {error && <div className="error chat-error">{error}</div>}
        <form className="composer" onSubmit={sendMessage}>
          <input value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Find vegetarian food under ₹500…" />
          <button type="submit" disabled={loading}>Send</button>
        </form>
      </section>
      <aside className="cart-panel">
        <h2>Your cart</h2>
        {cart.items?.length === 0 ? <p className="muted">Your cart is empty.</p> : (
          cart.items?.map((item) => (
            <div className="cart-item" key={item.id}>
              <div><strong>{item.dish_name}</strong><small>Qty {item.quantity} × ₹{item.unit_price}</small></div>
              <strong>₹{item.item_total}</strong>
            </div>
          ))
        )}
        <div className="totals"><span>Subtotal</span><strong>₹{cart.subtotal || "0.00"}</strong></div>
        {preview ? (
          <div className="preview">
            <h3>Confirm order</h3>
            <p>Total ₹{preview.total}</p>
            <p>Delivery to {preview.delivery_address}</p>
            <button onClick={confirmOrder}>Yes, place order</button>
            <button className="secondary" onClick={() => setPreview(null)}>Cancel</button>
          </div>
        ) : (
          <button className="preview-button" onClick={previewOrder} disabled={!cart.items?.length}>Preview order</button>
        )}
      </aside>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);
