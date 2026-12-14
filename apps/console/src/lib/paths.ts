/** The CRM is served under this path on each website's own address (flyzenia.com/crm, <agency>.flyzenia.com/crm).
 * Keep in step with basePath in next.config.ts. */
export const CRM_BASE = "/crm";

/** A CRM path for plain <a> links and downloads (Next's <Link> and redirect() add the base path themselves). */
export const crmHref = (path: string) => `${CRM_BASE}${path}`;
