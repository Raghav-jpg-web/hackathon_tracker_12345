/**
 * Next.js Server Route Handler (Backend-For-Frontend Proxy with Owner Authentication Gate).
 *
 * Security Architecture:
 * - Public routes (/hackathons, /hackathons/filters, /hackathons/{id}) are accessible without auth.
 * - Owner-protected routes (/preferences, /recommendations, /notifications, /hackathons/following, /hackathons/:id/follow)
 *   STRICTLY REQUIRE a valid `owner_session` HttpOnly cookie.
 * - If unauthenticated, the proxy immediately returns 401 Unauthorized WITHOUT calling the backend
 *   and WITHOUT attaching any owner secret.
 * - Only after verifying the owner's session does the server inject `X-Owner-Key`.
 * - Browser client NEVER sees, stores, or receives the `OWNER_API_KEY`.
 */

import { NextRequest, NextResponse } from 'next/server';
import { verifyOwnerSessionToken } from '@/lib/auth';

const BACKEND_URL = process.env.BACKEND_URL || 'http://127.0.0.1:8000';
const OWNER_API_KEY = process.env.OWNER_API_KEY || 'test-owner-secret-key-12345';

export async function GET(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return handleProxy(request, await params, 'GET');
}

export async function POST(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return handleProxy(request, await params, 'POST');
}

export async function PUT(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return handleProxy(request, await params, 'PUT');
}

export async function DELETE(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return handleProxy(request, await params, 'DELETE');
}

function isPublicRoute(pathSegments: string[], method: string): boolean {
  if (method !== 'GET') return false;

  const path = pathSegments.join('/');

  // GET /hackathons
  if (path === 'hackathons') return true;

  // GET /hackathons/filters
  if (path === 'hackathons/filters') return true;

  // GET /health
  if (path === 'health') return true;

  // GET /hackathons/{id} (excluding /hackathons/following, and follow/unfollow)
  if (pathSegments[0] === 'hackathons' && pathSegments.length === 2) {
    if (pathSegments[1] !== 'following') {
      return true;
    }
  }

  return false;
}

async function handleProxy(
  request: NextRequest,
  params: { path: string[] },
  method: string
) {
  const pathSegments = params.path;
  const subpath = pathSegments.join('/');
  const isPublic = isPublicRoute(pathSegments, method);

  // Read session cookie
  const sessionToken = request.cookies.get('owner_session')?.value;
  const isOwnerAuthenticated = verifyOwnerSessionToken(sessionToken);

  // If this is an owner-protected route and the caller is not authenticated:
  if (!isPublic && !isOwnerAuthenticated) {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: 401,
          message: 'Owner authentication required. Please sign in to the owner portal.',
        },
      },
      { status: 401 }
    );
  }

  const searchParams = request.nextUrl.search;
  const targetUrl = `${BACKEND_URL}/api/v1/${subpath}${searchParams}`;

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };

  // ONLY attach OWNER_API_KEY when the owner is cryptographically authenticated
  if (isOwnerAuthenticated && OWNER_API_KEY) {
    headers['X-Owner-Key'] = OWNER_API_KEY;
  }

  let body: string | undefined = undefined;
  if (['POST', 'PUT', 'PATCH'].includes(method)) {
    try {
      body = await request.text();
    } catch {
      // Ignore body read error for empty payloads
    }
  }

  try {
    const backendRes = await fetch(targetUrl, {
      method,
      headers,
      body: body && body.length > 0 ? body : undefined,
      cache: 'no-store',
    });

    const responseText = await backendRes.text();
    return new NextResponse(responseText, {
      status: backendRes.status,
      headers: {
        'Content-Type': backendRes.headers.get('Content-Type') || 'application/json',
      },
    });
  } catch (err: any) {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: 502,
          message: `Backend connection error: ${err.message || 'Unable to reach backend API service.'}`,
        },
      },
      { status: 502 }
    );
  }
}
