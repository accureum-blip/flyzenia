import Image from "next/image";
import type { ResultPhoto as Photo } from "@/lib/result-photos";

/** A hotel or car photo on a results card. Stock photos say so, so nobody takes them for the real hotel or car. */
export function ResultPhoto({ photo, alt, stockLabel, className = "" }: {
  photo: Photo; alt: string; stockLabel: string; className?: string;
}) {
  return (
    <div className={`relative overflow-hidden bg-slate-100 ${className}`}>
      {photo.supplier
        // Supplier photos come from their own servers (car images are cut-outs on white).
        // eslint-disable-next-line @next/next/no-img-element
        ? <img src={photo.src} alt={alt} loading="lazy"
               className={`absolute inset-0 h-full w-full ${photo.fit === "contain" ? "bg-white object-contain p-2" : "object-cover"}`} />
        : <Image src={photo.src} alt={alt} fill sizes="(min-width: 768px) 224px, 100vw" className="object-cover" />}
      {!photo.supplier && (
        <span className="absolute bottom-2 left-2 rounded bg-black/55 px-1.5 py-0.5 text-[10px] font-medium text-white">{stockLabel}</span>
      )}
    </div>
  );
}
