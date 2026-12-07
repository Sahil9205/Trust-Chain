type PetKind = "wave" | "right";

const PETS: Record<
  PetKind,
  { src: string; poster: string; width: number; height: number }
> = {
  wave: {
    src: "/mascot/dinosaur-wave.webp",
    poster: "/mascot/dinosaur-poster.webp",
    width: 293,
    height: 463,
  },
  right: {
    src: "/mascot/dinosaur-right.webp",
    poster: "/mascot/dinosaur-poster.webp",
    width: 293,
    height: 463,
  },
};

/**
 * Desk pet — Bring Them to Life dinosaur WebP.
 * `wave` sits by the TrustChain logo; `right` sits after About.
 */
export function HeaderPet({ kind = "wave" }: { kind?: PetKind }) {
  const pet = PETS[kind];
  return (
    <picture className="relative z-10 block shrink-0" title="Desk pet">
      <source
        media="(prefers-reduced-motion: reduce)"
        srcSet={pet.poster}
        type="image/webp"
      />
      <img
        src={pet.src}
        alt=""
        width={pet.width}
        height={pet.height}
        draggable={false}
        className="h-[72px] w-auto max-w-none select-none"
        aria-hidden
      />
    </picture>
  );
}
