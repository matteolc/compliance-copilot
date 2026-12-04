import { useState } from "react";

export function Templates() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--templates">
      <h2>Templates</h2>
      <input
        aria-label="Search templates"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/templates/new">Add templates</a>
    </section>
  );
}
