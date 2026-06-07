import 'package:flutter_test/flutter_test.dart';
import 'package:pickup_mobile/services/secure_session_store.dart';

class MemoryTokenStorage implements TokenStorage {
  final Map<String, String> values = {};

  @override
  Future<void> write({required String key, required String? value}) async {
    if (value == null) {
      values.remove(key);
    } else {
      values[key] = value;
    }
  }

  @override
  Future<String?> read({required String key}) async => values[key];

  @override
  Future<void> delete({required String key}) async {
    values.remove(key);
  }
}

void main() {
  test('secure session store persists refresh token only', () async {
    final store = SecureSessionStore(storage: MemoryTokenStorage());
    await store.writeRefreshToken('refresh');
    expect(await store.readRefreshToken(), 'refresh');
    await store.clear();
    expect(await store.readRefreshToken(), isNull);
  });
}
