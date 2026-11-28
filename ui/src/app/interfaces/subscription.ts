export interface SubscriptionRow {
  id: string;
  name: string;
  url: string;
  enabled: boolean;
  check_interval_minutes: number;
  download_type: string;
  codec: string;
  format: string;
  quality: string;
  folder: string;
  title_regex?: string;
  skip_subscriber_only?: boolean;
  upload_to_s3?: boolean;
  s3_delete_local?: boolean;
  s3_folder?: string;
  clip_start?: number | null;
  clip_end?: number | null;
  last_checked: number | null;
  seen_count: number;
  error: string | null;
}
