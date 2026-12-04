import { useState } from "react";

export function Members() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--members">
      <h2>Members</h2>
      <input
        aria-label="Search members"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/members/new">Add members</a>
    </section>
  );
}
