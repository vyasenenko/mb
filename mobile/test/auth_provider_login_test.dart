import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pickup_mobile/models/auth_login_result.dart';
import 'package:pickup_mobile/providers/auth_provider.dart';
import 'package:pickup_mobile/services/secure_session_store.dart';

import 'auth_provider_test.dart';

void main() {
  test('login returns invalidCredentials on 401', () async {
    final provider = AuthProvider(
      store: SecureSessionStore(storage: MemoryTokenStorage()),
      httpClient: MockClient((request) async {
        return http.Response('{"error":{"code":"auth.credentials_invalid"}}', 401);
      }),
    );

    final result = await provider.login('driver@demo.local', 'wrong');
    expect(result.success, isFalse);
    expect(result.failureKind, AuthLoginFailureKind.invalidCredentials);
    expect(result.message, 'Invalid credentials');
  });

  test('login returns serverError on 500', () async {
    final provider = AuthProvider(
      store: SecureSessionStore(storage: MemoryTokenStorage()),
      httpClient: MockClient((request) async {
        return http.Response('internal error', 500);
      }),
    );

    final result = await provider.login('driver@demo.local', 'DemoPass123!');
    expect(result.success, isFalse);
    expect(result.failureKind, AuthLoginFailureKind.serverError);
    expect(result.statusCode, 500);
    expect(result.message, contains('Server error (500)'));
  });

  test('login returns networkError on transport failure', () async {
    final provider = AuthProvider(
      store: SecureSessionStore(storage: MemoryTokenStorage()),
      httpClient: MockClient((request) async {
        throw http.ClientException('Connection refused');
      }),
    );

    final result = await provider.login('driver@demo.local', 'DemoPass123!');
    expect(result.success, isFalse);
    expect(result.failureKind, AuthLoginFailureKind.networkError);
    expect(result.message, contains('Cannot reach server'));
  });

  test('login succeeds on 200', () async {
    final provider = AuthProvider(
      store: SecureSessionStore(storage: MemoryTokenStorage()),
      httpClient: MockClient((request) async {
        return http.Response(
          '{"access_token":"access","refresh_token":"refresh","token_type":"bearer",'
          '"user_id":"00000000-0000-0000-0000-000000000001",'
          '"organization_id":"00000000-0000-0000-0000-000000000002","role":"driver"}',
          200,
        );
      }),
    );

    final result = await provider.login('driver@demo.local', 'DemoPass123!');
    expect(result.success, isTrue);
    expect(provider.isAuthenticated, isTrue);
    expect(provider.accessToken, 'access');
  });
}
