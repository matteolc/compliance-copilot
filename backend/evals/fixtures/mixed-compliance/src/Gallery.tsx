const ITEMS = [
  { id: 1, src: "/p/chair.jpg", name: "Oak dining chair" },
  { id: 2, src: "/p/desk.jpg", name: "Walnut writing desk" },
];

export function Gallery() {
  return (
    <ul className="gallery">
      {ITEMS.map((item) => (
        <li key={item.id}>
          <img src={item.src} alt={item.name} className="gallery__image" />
          <span>{item.name}</span>
        </li>
      ))}
    </ul>
  );
}
