import { NextRequest, NextResponse } from 'next/server';
import { createOwnerSessionToken, verifyOwnerApiKey } from '@/lib/auth';

export async function POST(request: NextRequest) {
  try {
    const body = await request.json();
    const { apiKey } = body;

    if (!verifyOwnerApiKey(apiKey)) {
      return NextResponse.json(
        { success: false, error: 'Invalid owner key. Access denied.' },
        { status: 401 }
      );
    }

    const sessionToken = createOwnerSessionToken();
    const response = NextResponse.json({
      success: true,
      message: 'Owner session established.',
    });

    // Secure HttpOnly cookie
    response.cookies.set('owner_session', sessionToken, {
      httpOnly: true,
      secure: process.env.NODE_ENV === 'production',
      sameSite: 'lax',
      path: '/',
      maxAge: 7 * 24 * 3600, // 7 days
    });

    return response;
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: 'Invalid authentication request payload.' },
      { status: 400 }
    );
  }
}
