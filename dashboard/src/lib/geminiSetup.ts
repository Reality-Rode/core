// A browser-selected Google download can contain endpoints and redirect URLs.
// The local provider uses fixed Google endpoints. Forward only its registration.
export async function geminiSetupRequest(file: File, consent: boolean) {
  if (!consent || !/\.json$/i.test(file.name) || !file.size || file.size > 16 * 1024) {
    throw new Error("REFUSE_GEMINI_CLIENT");
  }
  try {
    const data = JSON.parse(await file.text());
    const installed = data?.installed;
    if (Object.keys(data).length !== 1 || !installed || typeof installed !== "object") throw new Error();
    const { client_id, project_id, client_secret } = installed;
    if (typeof client_id !== "string" || !/^[A-Za-z0-9_-]{1,240}\.apps\.googleusercontent\.com$/.test(client_id) ||
        typeof project_id !== "string" || !/^[a-z][a-z0-9-]{4,28}[a-z0-9]$/.test(project_id) ||
        (client_secret !== undefined && (typeof client_secret !== "string" || !/^[A-Za-z0-9_-]{1,256}$/.test(client_secret)))) {
      throw new Error();
    }
    return { consent: true, client: { installed: { client_id, project_id, ...(client_secret && { client_secret }) } } };
  } catch {
    // JSON parser and file system errors can contain parts of the original file.
    throw new Error("REFUSE_GEMINI_CLIENT");
  }
}
