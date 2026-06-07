import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pickup_mobile/services/api_client.dart';

void main() {
  test('select organization sends refresh body and access header', () async {
    http.Request? captured;
    final client = ApiClient(
      getAccessToken: () async => 'access-token',
      getRefreshToken: () async => 'refresh-token',
      storeTokens: ({required String accessToken, String? refreshToken}) async {},
      clearTokens: () async {},
      onAuthFailure: () async {},
      httpClient: MockClient((request) async {
        captured = request;
        return http.Response(jsonEncode({'access_token': 'new-access'}), 200);
      }),
    );

    await client.post(
      '/api/v1/auth/select-organization',
      body: {
        'organization_id': '00000000-0000-0000-0000-000000000001',
        'refresh_token': 'refresh-token',
      },
      auth: true,
    );

    expect(captured, isNotNull);
    expect(captured!.headers['Authorization'], 'Bearer access-token');
    expect(captured!.headers['X-Client-Platform'], 'mobile');
    final body = jsonDecode(captured!.body) as Map<String, dynamic>;
    expect(body['refresh_token'], 'refresh-token');
  });
}
