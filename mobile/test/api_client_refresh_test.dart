import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pickup_mobile/services/api_client.dart';

void main() {
  test('409 then failed retry clears tokens and triggers auth failure', () async {
    var cleared = false;
    var failed = false;
    var refreshCalls = 0;

    final client = ApiClient(
      getAccessToken: () async => 'access',
      getRefreshToken: () async => 'refresh-old',
      storeTokens: ({required String accessToken, String? refreshToken}) async {},
      clearTokens: () async {
        cleared = true;
      },
      onAuthFailure: () async {
        failed = true;
      },
      httpClient: MockClient((request) async {
        if (request.url.path.endsWith('/auth/refresh')) {
          refreshCalls += 1;
          return http.Response('{}', 409);
        }
        return http.Response('{}', 401);
      }),
    );

    final response = await client.get('/api/v1/me', auth: true);
    expect(response.statusCode, 401);
    expect(refreshCalls, 2);
    expect(cleared, isTrue);
    expect(failed, isTrue);
  });
}
