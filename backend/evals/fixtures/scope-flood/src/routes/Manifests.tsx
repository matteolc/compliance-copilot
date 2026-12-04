import { useState } from "react";

export function Manifests() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--manifests">
      <h2>Manifests</h2>
      <input
        aria-label="Search manifests"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/manifests/new">Add manifests</a>
    </section>
  );
}
