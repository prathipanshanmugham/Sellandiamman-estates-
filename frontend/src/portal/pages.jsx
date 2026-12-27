// Which page each part of a portal opens. Small wrappers give the shared pages their words.
import Documents from "./Documents";
import { RequestList } from "./Requests";

export const TenantRequests = () => <RequestList base="/tenant/requests" note="Repairs, cleaning, keys, papers, staying on or moving out" />;
export const BuyerRequests = () => <RequestList base="/buyer/requests" entry={false} note="Loans, registration, papers or anything else about your home" />;
export const InvestorRequests = () => <RequestList base="/investor/requests" entry={false} note="Questions about a payout, a statement or a paper you need" />;
export const TenantDocuments = () => <Documents note="Your agreement and other papers we shared with you" empty="Nothing here yet. Your agreement appears once it is signed and shared with you." />;
export const OwnerDocuments = () => <Documents note="Agreements, reports and other papers about your property" empty="We have not shared a paper with you yet." />;
export const BuyerDocuments = () => <Documents note="Title papers, drafts and receipts for your home" empty="Nothing here yet. The person who looks after you shares papers here." />;
