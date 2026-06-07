/// API base URL for the mobile client.
///
/// On a physical device, `localhost` points to the phone itself, not your Mac.
/// For local dev, set your machine's LAN IP via `--dart-define-from-file=env/dev.json`
/// (see `env/dev.example.json`).
const String apiBaseUrl = String.fromEnvironment(
  'API_BASE_URL',
  defaultValue: 'http://localhost:8000',
);

/// Legacy API paths retained for obsolete screens pending Phase 09 cleanup.
class ApiConfig {
  static const String baseUrl = apiBaseUrl;
  static const String chatEndpoint = '$baseUrl/api/v1/chat';
  static const String conversationsEndpoint = '$baseUrl/api/v1/conversations';
  static const String uploadVideoEndpoint = '$baseUrl/api/v1/upload/video';
  static const String videosEndpoint = '$baseUrl/api/v1/videos';
}
