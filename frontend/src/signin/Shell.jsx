import { Link } from "react-router-dom";
import { ChevronLeft } from "lucide-react";
import { Logo } from "../shared/brand/Logo";
import { asset } from "../shared/links";
import { useHomeScreenIcon } from "../shared/meta";

// Each kind of person has a sign-in page of their own. The account decides what opens after it.
export const KINDS = {
  customer: { title: "Customer login", img: "/images/apartment2.jpg", aside: "Rent, bills, statements, purchases and investments with Sellandiamman, in one place." },
  staff: { title: "Staff sign in", img: "/images/commercial.jpg", aside: "Enquiries, properties, leases and money for Sellandiamman Estates, in one place.", note: "For the Sellandiamman team only." },
  tenant: { title: "Tenant sign in", img: "/images/apartment2.jpg", aside: "Your rent, receipts, EB and water bills, deposit and repair requests, in one place.", note: "Your property manager makes your login. Ask them if you do not have one." },
  owner: { title: "Owner or lessor sign in", img: "/images/villa.jpg", aside: "Rent collected for you, monthly statements, bills and repairs for every property we look after.", note: "Our team makes your login when we list or manage your property." },
  buyer: { title: "Buyer sign in", img: "/images/house.jpg", aside: "Follow your purchase step by step: visits, homes picked for you and your papers.", note: "The person who looks after you at Sellandiamman makes your login." },
  investor: { title: "Investor sign in", img: "/images/estate.jpg", aside: "Your holdings, payouts and statements, with news from every project.", note: "The person who looks after you at Sellandiamman makes your login." },
};

export function Shell({ title, children, kind = "staff" }) {
  const k = KINDS[kind] || KINDS.staff;
  useHomeScreenIcon(k === KINDS.staff ? "staff" : "customer");
  return (
    <div className="grid min-h-screen bg-white lg:grid-cols-2">
      <div className="relative hidden lg:block"><img src={asset(k.img)} alt="" className="absolute inset-0 h-full w-full object-cover" /><div className="absolute inset-0 bg-slate-900/70" />
        <div className="relative flex h-full flex-col justify-between p-10"><Link to="/" aria-label="Sellandiamman Estates, home page"><Logo tone="dark" size="lg" /></Link><p className="max-w-md font-heading text-3xl text-white" data-testid="login-aside">{k.aside}</p></div>
      </div>
      <main className="flex justify-center px-5 py-8 sm:items-center sm:p-10"><div className="w-full max-w-sm">
        <Link to="/" className="lg:hidden" aria-label="Sellandiamman Estates, home page"><Logo /></Link>
        <h1 className="mt-10 font-heading text-2xl font-semibold lg:mt-0" data-testid="login-title">{title}</h1>{children}
        <Link to="/" className="tap mt-8 inline-flex items-center gap-1 text-sm text-slate-600 hover:underline"><ChevronLeft size={15} />Back to the website</Link>
      </div></main>
    </div>
  );
}
