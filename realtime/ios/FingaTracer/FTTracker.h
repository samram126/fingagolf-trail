// Objective-C face of the C++ tracker core, so Swift can use it.
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>

NS_ASSUME_NONNULL_BEGIN

@interface FTTracker : NSObject

/// Checks a training file (ball_model.json). Returns the number of trees, or 0 with a reason.
+ (NSInteger)checkModel:(NSData *)json reason:(NSString *_Nullable *_Nullable)reason;

- (nullable instancetype)initWithWidth:(int)width height:(int)height fps:(double)fps
                                 model:(NSData *)json reason:(NSString *_Nullable *_Nullable)reason;

/// One BGRA camera frame. Returns the tracker state: IDLE, TRACKING, UNCERTAIN, WAITING or DONE.
- (NSString *)processBGRA:(const uint8_t *)base bytesPerRow:(size_t)stride frame:(int64_t)seq;

/// Clear the trail and start fresh.
- (void)clear;

/// Measured trail points of the current shot, one array of CGPoint (NSValue) per segment.
- (NSArray<NSArray<NSValue *> *> *)segments;

/// Where the tracker expects the ball now (only while it is following one).
- (BOOL)currentX:(double *)x y:(double *)y measured:(BOOL *)measured;

@property (nonatomic, readonly) int width;
@property (nonatomic, readonly) int height;

@end

NS_ASSUME_NONNULL_END
