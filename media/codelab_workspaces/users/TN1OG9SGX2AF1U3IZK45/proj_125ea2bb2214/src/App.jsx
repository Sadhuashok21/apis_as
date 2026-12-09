import React, { useState } from 'react';

export default function App() {
  const [count, setCount] = useState(0);

  return (
    <div style={{ fontFamily: 'system-ui, sans-serif', padding: '40px', background: '#090d16', color: '#f1f5f9', minHeight: '100vh' }}>
      <h1 style={{ color: '#6366f1' }}>⚛️ Welcome to React CodeLab!</h1>
      <p>Edit <code>src/App.jsx</code> to watch instant updates.</p>
      <button 
        onClick={() => setCount(c => c + 1)}
        style={{ background: '#4f46e5', color: '#fff', border: 'none', padding: '10px 20px', borderRadius: '8px', fontSize: '16px', cursor: 'pointer' }}
      >
        Count is: {count}
      </button>
    </div>
  );
}
