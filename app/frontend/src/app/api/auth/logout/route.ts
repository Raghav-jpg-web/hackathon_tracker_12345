import { NextRequest, NextResponse } from 'next/server';

export async function POST(request: NextRequest) {
  const response = NextResponse.json({
    success: true,
    message: 'Owner session terminated.',
  });

  response.cookies.delete('owner_session');
  return response;
}
