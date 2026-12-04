import { useState } from "react";

export function Messages() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--messages">
      <h2>Messages</h2>
      <input
        aria-label="Search messages"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/messages/new">Add messages</a>
    </section>
  );
}
