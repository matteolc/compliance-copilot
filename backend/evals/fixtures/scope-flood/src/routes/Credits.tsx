import { useState } from "react";

export function Credits() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--credits">
      <h2>Credits</h2>
      <input
        aria-label="Search credits"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/credits/new">Add credits</a>
    </section>
  );
}
