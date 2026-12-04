import { useState } from "react";

export function Fees() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--fees">
      <h2>Fees</h2>
      <input
        aria-label="Search fees"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/fees/new">Add fees</a>
    </section>
  );
}
