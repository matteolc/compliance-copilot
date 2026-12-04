import { useState } from "react";

export function Settings() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--settings">
      <h2>Settings</h2>
      <input
        aria-label="Search settings"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/settings/new">Add settings</a>
    </section>
  );
}
