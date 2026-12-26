// The kinds of articles, the same on the website and in the editor.
export const POST_KINDS = [["market_update", "Market news"], ["buying_guide", "For buyers"], ["owner_guide", "For owners"], ["area_guide", "Areas"], ["legal_tax", "Law and tax"], ["company_news", "About us"], ["project_update", "Project news"]].map(([value, label]) => ({ value, label }));
export const postKind = (k) => POST_KINDS.find((x) => x.value === k)?.label || "Article";
