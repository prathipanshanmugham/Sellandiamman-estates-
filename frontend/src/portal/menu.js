// What each kind of customer finds in their portal. The first four sit on the phone's bottom bar, the rest behind "More".
import { CalendarDays, FileSpreadsheet, FileText, Home, IndianRupee, MessageSquare, Newspaper, Receipt, Wallet } from "lucide-react";

export const PORTAL_MENU = {
  tenant: { title: "Tenant", tabs: [["", "Home", Home], ["rent", "Rent", IndianRupee], ["bills", "Bills", Receipt], ["requests", "Requests", MessageSquare], ["documents", "Documents", FileText]],
    foot: "Rent and bills are collected for your owner. Pay only to the account shown here: we never call to ask for money to another one." },
  owner: { title: "Owner", tabs: [["", "Home", Home], ["rent", "Rent", IndianRupee], ["statements", "Statements", FileSpreadsheet], ["requests", "Requests", MessageSquare], ["bills", "Tenants' bills", Receipt], ["stays", "Short stays", CalendarDays], ["documents", "Documents", FileText]],
    foot: "Your rent and deposits are kept apart from our own money until they are paid to you." },
  buyer: { title: "Buyer", tabs: [["", "Home", Home], ["requests", "Requests", MessageSquare], ["documents", "Documents", FileText]],
    foot: "Prices and dates are as agreed with the seller, and can change until the registration." },
  investor: { title: "Investor", tabs: [["", "Home", Home], ["payouts", "Payouts", Wallet], ["updates", "News", Newspaper], ["documents", "Documents", FileText], ["requests", "Requests", MessageSquare]],
    foot: "Between two valuations, values are estimates and not a price anyone has promised. Money in property can lose value, and earlier returns do not promise later ones." },
};
