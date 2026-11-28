import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting, HttpTestingController } from '@angular/common/http/testing';
import { Subject } from 'rxjs';
import { SubscriptionsService, SubscribePayload } from './subscriptions.service';
import { MeTubeSocket } from './metube-socket.service';

class MeTubeSocketStub {
  private subjects: Record<string, Subject<string>> = {};

  fromEvent(event: string) {
    if (!this.subjects[event]) {
      this.subjects[event] = new Subject<string>();
    }
    return this.subjects[event].asObservable();
  }
}

function basePayload(): SubscribePayload {
  return {
    url: 'https://example.com/channel',
    downloadType: 'video',
    codec: 'auto',
    quality: 'best',
    format: 'any',
    folder: '',
    customNamePrefix: '',
    playlistItemLimit: 0,
    autoStart: true,
    splitByChapters: false,
    sponsorblock: false,
    uploadToS3: false,
    s3DeleteLocal: false,
    s3Folder: '',
    audioTags: 'with_cover',
    chapterTemplate: '',
    subtitleLanguage: 'en',
    subtitleMode: 'prefer_manual',
    ytdlOptionsPresets: [],
    ytdlOptionsOverrides: '',
    clipStart: '',
    clipEnd: '',
    checkIntervalMinutes: 60,
    titleRegex: '',
    skipSubscriberOnly: false,
  };
}

describe('SubscriptionsService', () => {
  let httpMock: HttpTestingController;
  let service: SubscriptionsService;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      providers: [
        SubscriptionsService,
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: MeTubeSocket, useValue: new MeTubeSocketStub() },
      ],
    }).compileComponents();

    service = TestBed.inject(SubscriptionsService);
    httpMock = TestBed.inject(HttpTestingController);
  });

  it('subscribe() carries the upload_to_s3 and s3_delete_local flags', () => {
    service.subscribe({ ...basePayload(), uploadToS3: true, s3DeleteLocal: true }).subscribe();
    const req = httpMock.expectOne('subscribe');
    expect(req.request.body).toEqual(expect.objectContaining({ upload_to_s3: true, s3_delete_local: true }));
    req.flush({ status: 'ok' });
  });

  it('subscribe() carries the s3 folder', () => {
    service.subscribe({ ...basePayload(), s3Folder: 'shows/' }).subscribe();
    const req = httpMock.expectOne('subscribe');
    expect(req.request.body).toEqual(expect.objectContaining({ s3_folder: 'shows/' }));
    req.flush({ status: 'ok' });
  });

  it('subscribe() carries the sponsorblock flag', () => {
    service.subscribe({ ...basePayload(), sponsorblock: true }).subscribe();
    const req = httpMock.expectOne('subscribe');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual(expect.objectContaining({ sponsorblock: true }));
    req.flush({ status: 'ok' });
  });

  it('subscribe() carries the audio tags choice', () => {
    service
      .subscribe({ ...basePayload(), downloadType: 'audio', format: 'auto', audioTags: 'none' })
      .subscribe();
    const req = httpMock.expectOne('subscribe');
    expect(req.request.body).toEqual(expect.objectContaining({ audio_tags: 'none' }));
    req.flush({ status: 'ok' });
  });

  it('subscribe() sends the flag off by default', () => {
    service.subscribe(basePayload()).subscribe();
    const req = httpMock.expectOne('subscribe');
    expect(req.request.body).toEqual(expect.objectContaining({ sponsorblock: false }));
    req.flush({ status: 'ok' });
  });
});
