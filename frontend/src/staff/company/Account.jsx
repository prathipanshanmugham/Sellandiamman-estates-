import { useState } from "react";
import { patch } from "../../shared/api";
import { act } from "../../shared/dialogs";
import { Fields, FormError, useForm } from "../../shared/form";
import { useGet } from "../../shared/load";
import { useMeta } from "../../shared/meta";
import { useAuth } from "../../shared/session";
import { PageHeader, Section } from "../../shared/view";
import { SecuritySections } from "../../signin/Security";
import { Avatar } from "./people";

// A phone photo is several megabytes; the team page needs a small square.
async function square(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error("This picture could not be read. Use a JPG or PNG.")); i.src = url; });
    const s = Math.min(img.width, img.height);
    const c = document.createElement("canvas");
    c.width = 240; c.height = 240;
    c.getContext("2d").drawImage(img, (img.width - s) / 2, (img.height - s) / 2, s, s, 0, 0, 240, 240);
    return c.toDataURL("image/jpeg", 0.82);
  } finally { URL.revokeObjectURL(url); }
}

export default function Account() {
  useMeta({ title: "My account", noindex: true });
  const { user, refresh } = useAuth();
  const org = useGet("/team/org");
  const f = useForm({ phone: user.phone || "", whatsapp: user.whatsapp || "" });
  const [photo, setPhoto] = useState(null);
  const now = photo || org.data?.people.find((p) => p.id === user.id)?.photo;
  const save = async (e) => { e.preventDefault(); if (await f.send(() => patch("/team/me", { phone: f.values.phone || null, whatsapp: f.values.whatsapp || null }))) { await act(refresh, "Saved"); f.reset(f.values); } };
  const pick = async (e) => {
    const file = e.target.files[0]; e.target.value = "";
    if (file) act(async () => { const p = await square(file); await patch("/team/me", { photo: p }); setPhoto(p); }, "Photo changed");
  };
  return (
    <div data-testid="security-page">
      <PageHeader title="My account" sub={`${user.name} · ${user.role_label} · ${user.email}`} />
      <div className="grid items-start gap-4 sm:gap-6 xl:grid-cols-2">
        <Section title="How colleagues reach me" note="Shown on the team page.">
          <div className="mb-4 flex items-center gap-4"><Avatar p={{ name: user.name, photo: now }} size={64} /><label className="btn-line btn-sm cursor-pointer">Change my photo<input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={pick} /></label></div>
          <form onSubmit={save} className="space-y-4">
            <Fields values={f.values} set={f.set} fields={[{ name: "phone", label: "Work phone", type: "tel" }, { name: "whatsapp", label: "WhatsApp", type: "tel" }]} />
            <FormError error={f.error} />
            <button className="btn-dark btn-sm" disabled={!f.changed || f.busy} data-testid="save-my-contact">{f.busy ? "Saving…" : "Save"}</button>
          </form>
        </Section>
        <SecuritySections />
      </div>
    </div>
  );
}
