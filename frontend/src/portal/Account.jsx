import { SecuritySections } from "../signin/Security";
import { useAuth } from "../shared/session";
import { Facts, Section } from "../shared/view";
import { phoneText } from "../shared/format";
import { Title } from "./parts";

export default function Account() {
  const { user } = useAuth();
  return <div className="space-y-4 sm:space-y-6"><Title>My account</Title><Section title="You" note="Something wrong? Ask us under Requests, and we correct it."><Facts items={[["Name", user.name], ["Email, for signing in", user.email], ["Mobile", phoneText(user.phone)]]} /></Section><SecuritySections /></div>;
}
