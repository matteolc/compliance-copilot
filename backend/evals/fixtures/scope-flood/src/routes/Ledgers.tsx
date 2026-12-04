import { useState } from "react";

export function Ledgers() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--ledgers">
      <h2>Ledgers</h2>
      <input
        aria-label="Search ledgers"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/ledgers/new">Add ledgers</a>
    </section>
  );
}
