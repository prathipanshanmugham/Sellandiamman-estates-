// Words about investments, the same for staff and investors.
import { options } from "./format";

export const pct = (v) => (v == null ? "-" : `${Math.round(v * 10) / 10}%`);
export const PROJECT_KINDS = options([["rental_income", "Rental income"], ["commercial_lease", "Commercial lease"], ["short_stay", "Short stays"], ["land_bank", "Land"], ["development", "Building project"]]);
export const PROJECT_STATUS = options([["open", "Taking money"], ["funded", "Fully funded"], ["operating", "Running"], ["exiting", "Being sold"], ["exited", "Closed"]]);
export const PAYOUTS = options([["rental_income", "Rental income"], ["profit_share", "Share of profit"], ["interest", "Interest"], ["capital_return", "Capital given back"]]);
export const BASIS = options([["internal", "Our estimate"], ["valuer", "Registered valuer"], ["sale_offer", "An offer we got"], ["guideline", "Guideline value"]]);
export const word = (list, v) => list.find((x) => x.value === v)?.label || v;
