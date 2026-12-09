import crypto from 'crypto';

const OWNER_API_KEY = process.env.OWNER_API_KEY || 'test-owner-secret-key-12345';
const SESSION_TTL_SECONDS = 7 * 24 * 3600; // 7 days

/**
 * Creates a cryptographically signed session token for the owner.
 * Token format: <timestamp_hex>.<signature_hex>
 */
export function createOwnerSessionToken(): string {
  const timestamp = Math.floor(Date.now() / 1000).toString(16);
  const hmac = crypto.createHmac('sha256', OWNER_API_KEY);
  hmac.update(`owner:${timestamp}`);
  const signature = hmac.digest('hex');
  return `${timestamp}.${signature}`;
}

/**
 * Validates the owner session token.
 * Checks timestamp expiration and signature validity using constant-time comparison.
 */
export function verifyOwnerSessionToken(token?: string | null): boolean {
  if (!token) return false;

  const parts = token.split('.');
  if (parts.length !== 2) return false;

  const [timestampHex, signatureHex] = parts;
  const timestamp = parseInt(timestampHex, 16);
  if (isNaN(timestamp)) return false;

  // Check TTL
  const now = Math.floor(Date.now() / 1000);
  if (now - timestamp > SESSION_TTL_SECONDS || timestamp > now + 60) {
    return false; // Expired or future timestamp
  }

  // Verify HMAC signature
  const hmac = crypto.createHmac('sha256', OWNER_API_KEY);
  hmac.update(`owner:${timestampHex}`);
  const expectedSignature = hmac.digest('hex');

  // Constant-time comparison
  const sigBuffer = Buffer.from(signatureHex, 'hex');
  const expectedBuffer = Buffer.from(expectedSignature, 'hex');

  if (sigBuffer.length !== expectedBuffer.length) {
    return false;
  }

  return crypto.timingSafeEqual(sigBuffer, expectedBuffer);
}

/**
 * Compares an entered key to the server's OWNER_API_KEY in constant time.
 */
export function verifyOwnerApiKey(enteredKey?: string | null): boolean {
  if (!enteredKey) return false;
  const enteredBuf = Buffer.from(enteredKey);
  const realBuf = Buffer.from(OWNER_API_KEY);
  if (enteredBuf.length !== realBuf.length) return false;
  return crypto.timingSafeEqual(enteredBuf, realBuf);
}
