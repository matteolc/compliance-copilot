import { useState } from "react";

export function Tickets() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--tickets">
      <h2>Tickets</h2>
      <input
        aria-label="Search tickets"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/tickets/new">Add tickets</a>
    </section>
  );
}
