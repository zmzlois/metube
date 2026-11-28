import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, ChangeDetectorRef, Component, inject, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { NgbActiveModal } from '@ng-bootstrap/ng-bootstrap';
import { S3Settings } from '../interfaces';
import { DownloadsService } from '../services/downloads.service';

/**
 * Modal for the S3 storage settings. The secret key is write-only: the server
 * never sends it back, so it lives only in this input and is cleared on save.
 */
@Component({
  selector: 'app-s3-settings',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule],
  template: `
    <div class="modal-header">
      <h5 class="modal-title">S3 Storage</h5>
      <button type="button" class="btn-close" aria-label="Close" (click)="activeModal.dismiss()"></button>
    </div>
    <div class="modal-body">
      <div class="row g-3">
        <div class="col-12">
          <label class="form-label" for="s3-endpoint">Endpoint URL</label>
          <input id="s3-endpoint" class="form-control" name="endpoint_url" [(ngModel)]="form.endpoint_url"
            placeholder="https://&lt;account&gt;.r2.cloudflarestorage.com">
          <div class="form-text">Leave empty for AWS S3.</div>
        </div>
        <div class="col-md-6">
          <label class="form-label" for="s3-region">Region</label>
          <input id="s3-region" class="form-control" name="region" [(ngModel)]="form.region" placeholder="auto">
        </div>
        <div class="col-md-6">
          <label class="form-label" for="s3-bucket">Bucket</label>
          <input id="s3-bucket" class="form-control" name="bucket" [(ngModel)]="form.bucket">
        </div>
        <div class="col-md-6">
          <label class="form-label" for="s3-access-key">Access key ID</label>
          <input id="s3-access-key" class="form-control" name="access_key_id" autocomplete="off"
            [(ngModel)]="form.access_key_id">
        </div>
        <div class="col-md-6">
          <label class="form-label" for="s3-secret">Secret access key</label>
          <input id="s3-secret" type="password" class="form-control" name="secret_access_key"
            autocomplete="new-password" [(ngModel)]="secretAccessKey"
            [placeholder]="hasSecret ? 'saved — leave blank to keep' : ''">
        </div>
        <div class="col-md-6">
          <label class="form-label" for="s3-prefix">Key prefix</label>
          <input id="s3-prefix" class="form-control" name="prefix" [(ngModel)]="form.prefix" placeholder="metube/">
        </div>
        <div class="col-md-6">
          <label class="form-label" for="s3-public-url">Public base URL</label>
          <input id="s3-public-url" class="form-control" name="public_url" [(ngModel)]="form.public_url"
            placeholder="https://cdn.example.com">
        </div>
        <div class="col-12 form-text mt-0">
          The public base URL builds the link saved with each upload. Blank stores s3://bucket/key.
        </div>
      </div>
      @if (message) {
        <div class="alert mt-3 mb-0 py-2" [class.alert-success]="!isError" [class.alert-danger]="isError" role="alert">
          {{ message }}
        </div>
      }
    </div>
    <div class="modal-footer">
      <button type="button" class="btn btn-secondary" (click)="activeModal.close()">Close</button>
      <button type="button" class="btn btn-primary" [disabled]="saving" (click)="save()">Save</button>
    </div>
  `,
})
export class S3SettingsComponent implements OnInit {
  readonly activeModal = inject(NgbActiveModal);
  private downloads = inject(DownloadsService);
  private cdr = inject(ChangeDetectorRef);

  form = {
    endpoint_url: '',
    region: '',
    bucket: '',
    access_key_id: '',
    prefix: '',
    public_url: '',
  };
  secretAccessKey = '';
  hasSecret = false;
  saving = false;
  message = '';
  isError = false;

  ngOnInit() {
    this.downloads.getS3Settings().subscribe((settings) => {
      if (settings) {
        this.applySettings(settings);
      }
      this.cdr.markForCheck();
    });
  }

  save() {
    this.saving = true;
    this.message = '';
    this.downloads
      .saveS3Settings({ ...this.form, secret_access_key: this.secretAccessKey })
      .subscribe({
        next: (settings) => {
          this.applySettings(settings);
          this.showMessage('Saved.', false);
        },
        error: (err: HttpErrorResponse) => this.showMessage(errorText(err), true),
      });
  }

  private applySettings(settings: S3Settings) {
    this.form = {
      endpoint_url: settings.endpoint_url,
      region: settings.region,
      bucket: settings.bucket,
      access_key_id: settings.access_key_id,
      prefix: settings.prefix,
      public_url: settings.public_url,
    };
    this.hasSecret = settings.has_secret;
    this.secretAccessKey = '';
  }

  private showMessage(message: string, isError: boolean) {
    this.saving = false;
    this.message = message;
    this.isError = isError;
    this.cdr.markForCheck();
  }
}

// the server sends {error: '...'}, but take whatever text is around
function errorText(err: HttpErrorResponse): string {
  const body = err.error;
  if (typeof body === 'string' && body) {
    return body;
  }
  return body?.error || body?.msg || err.message || 'Could not save S3 settings';
}
