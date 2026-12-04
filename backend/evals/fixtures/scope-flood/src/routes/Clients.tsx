import { useState } from "react";

export function Clients() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--clients">
      <h2>Clients</h2>
      <input
        aria-label="Search clients"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/clients/new">Add clients</a>
    </section>
  );
}
