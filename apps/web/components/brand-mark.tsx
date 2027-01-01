export function BrandMark() {
  return (
    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground" aria-hidden="true">
      <span className="flex h-6 items-center gap-[2px]">
        {[6, 13, 22, 15, 10, 5].map((h, i) => (
          <span key={i} className="w-[2.5px] rounded-full bg-current" style={{ height: h }} />
        ))}
      </span>
    </span>
  );
}
