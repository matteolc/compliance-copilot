import { useState } from "react";

export function Partners() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--partners">
      <h2>Partners</h2>
      <input
        aria-label="Search partners"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/partners/new">Add partners</a>
    </section>
  );
}
