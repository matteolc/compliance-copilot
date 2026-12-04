import { useState } from "react";

export function Payouts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--payouts">
      <h2>Payouts</h2>
      <input
        aria-label="Search payouts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/payouts/new">Add payouts</a>
    </section>
  );
}
