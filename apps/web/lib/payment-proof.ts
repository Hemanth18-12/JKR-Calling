// The API serves authenticated screenshots from one same-origin route.
// Do not load provider URLs, even when an API response contains a URL field.
export function paymentProofPath(requestId: string) {
  return /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(requestId)
    ? `/api/v1/coins/screenshots/${requestId}`
    : undefined;
}
