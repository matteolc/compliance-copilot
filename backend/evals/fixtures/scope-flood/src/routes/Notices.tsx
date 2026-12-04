import { useState } from "react";

export function Notices() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--notices">
      <h2>Notices</h2>
      <input
        aria-label="Search notices"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/notices/new">Add notices</a>
    </section>
  );
}
