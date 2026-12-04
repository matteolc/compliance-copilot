import { useState } from "react";

export function Permissions() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--permissions">
      <h2>Permissions</h2>
      <input
        aria-label="Search permissions"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/permissions/new">Add permissions</a>
    </section>
  );
}
