import { useState } from "react";

export function Documents() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--documents">
      <h2>Documents</h2>
      <input
        aria-label="Search documents"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/documents/new">Add documents</a>
    </section>
  );
}
