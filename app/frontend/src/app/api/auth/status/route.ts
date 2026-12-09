import { NextRequest, NextResponse } from 'next/server';
import { verifyOwnerSessionToken } from '@/lib/auth';

export async function GET(request: NextRequest) {
  const token = request.cookies.get('owner_session')?.value;
  const isAuthenticated = verifyOwnerSessionToken(token);

  return NextResponse.json({
    authenticated: isAuthenticated,
  });
}
