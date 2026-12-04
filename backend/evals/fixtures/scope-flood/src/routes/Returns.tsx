import { useState } from "react";

export function Returns() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--returns">
      <h2>Returns</h2>
      <input
        aria-label="Search returns"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/returns/new">Add returns</a>
    </section>
  );
}
