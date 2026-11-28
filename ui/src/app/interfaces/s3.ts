// what GET s3/settings returns; the secret itself is never sent back.
// when the server has s3 settings turned off it sends just {enabled: false}
export interface S3Settings {
  enabled: boolean;
  endpoint_url: string;
  region: string;
  bucket: string;
  access_key_id: string;
  prefix: string;
  public_url: string;
  has_secret: boolean;
  configured: boolean;
}

// what POST s3/settings takes; an empty secret keeps the stored one
export type S3SettingsUpdate = Omit<S3Settings, 'enabled' | 'has_secret' | 'configured'> & {
  secret_access_key?: string;
};
