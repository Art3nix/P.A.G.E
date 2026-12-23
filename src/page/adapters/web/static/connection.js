// Talks to the server. Both the page and the dashboard use this.

let signedOut = () => {};

export class PageError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

// `action` runs when the server wants the owner to sign in.
export function onSignedOut(action) {
  signedOut = action;
}

// Sends a request, and returns what `read` makes of a good answer.
export async function send(path, options, read) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new PageError("offline", "P.A.G.E cannot be reached.");
  }
  if (response.ok) {
    const content = await read(response).catch(() => null);
    if (content !== null) return content;
  }
  const answer = await response.json().catch(() => null);
  if (response.status === 401) signedOut();
  throw new PageError(answer?.code ?? "crashed", answer?.message ?? "Something went wrong.");
}

// Asks for something, or changes something if there is a body.
export function call(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  return send(path, options, (response) => response.json());
}

// Marks a request, so that sending it again after a lost answer does nothing twice.
export function newKey() {
  return crypto.getRandomValues(new Uint32Array(4)).join("-");
}
